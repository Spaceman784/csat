from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import httpx
import logging
import os
import re
import uuid
from datetime import datetime
# pyrefly: ignore [missing-import]
from supabase import create_client, Client
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("csat")

app = FastAPI(title="Nap Chief CSAT")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# --- Clients ---
supabase: Client = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_SERVICE_KEY")
)

EXOTEL_ACCOUNT_SID    = os.getenv("EXOTEL_ACCOUNT_SID")
EXOTEL_API_KEY        = os.getenv("EXOTEL_API_KEY")
EXOTEL_API_TOKEN      = os.getenv("EXOTEL_API_TOKEN")
EXOTEL_VIRTUAL_NUMBER = os.getenv("EXOTEL_VIRTUAL_NUMBER")
EXOTEL_SUBDOMAIN      = os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com")
EXOTEL_DLT_ENTITY_ID  = os.getenv("EXOTEL_DLT_ENTITY_ID")
# Content Template ID — the field Exotel's API actually checks the message body against.
EXOTEL_DLT_TEMPLATE_ID = os.getenv("EXOTEL_DLT_TEMPLATE_ID")
# CTA ID — reference for the whitelisted URL on the DLT portal. Not a confirmed Exotel API
# field; kept here for visibility/future use, not currently sent in the send request.
EXOTEL_CTA_ID         = os.getenv("EXOTEL_CTA_ID")
# Sender ID/header the DLT template is registered under (e.g. "NAPCHF").
# Falls back to the plain virtual number if not set, for backward compatibility.
EXOTEL_SENDER_ID      = os.getenv("EXOTEL_SENDER_ID", EXOTEL_VIRTUAL_NUMBER)
APP_URL               = os.getenv("APP_URL", "http://localhost:8000").rstrip("/")
if not APP_URL.startswith(("http://", "https://")):
    APP_URL = f"https://{APP_URL}"


# =============================================================================
# HELPERS
# =============================================================================

def _last10(num) -> str:
    """
    Reduce a phone number to its last 10 digits so the same number compares equal across
    formats: '+919892702849', '09892702849' and '9892702849' all become '9892702849'.
    """
    d = re.sub(r"\D", "", str(num or ""))
    return d[-10:] if len(d) >= 10 else d


def _agent_directory() -> dict:
    """{last-10-digits: agent row} for every agent. Small table, so read fresh per webhook."""
    try:
        rows = supabase.table("agents").select("name,email,phone").execute().data or []
    except Exception:
        logger.warning("Could not load agents directory", exc_info=True)
        return {}
    return {_last10(r.get("phone")): r for r in rows if _last10(r.get("phone"))}


def resolve_parties(data: dict, is_inbound: bool):
    """
    Work out which number in the payload is the customer and which is the agent.
    Returns (customer_number, agent_row_or_None).

    Deliberately does NOT trust field positions. Exotel's status webhook and its Calls API
    disagree about what From/To mean — on an inbound webhook `To` is the ExoPhone, while the
    Calls API reports the agent there — and the outbound payload shape is undocumented. What
    we *can* rely on is that we know our own ExoPhone and our own agents' numbers, so:
      agent    = the number that matches the agents table
      customer = the number that is neither the ExoPhone nor a known agent
    That holds for inbound and outbound alike, whatever the field names turn out to be.
    """
    directory = _agent_directory()
    exophone  = _last10(EXOTEL_VIRTUAL_NUMBER)

    # The agent is whichever party we recognise. DialWhomNumber first (inbound flows dial the
    # agent), then From (outbound: the agent initiates the call), then the rest.
    agent_row, agent_num = None, ""
    for f in ("DialWhomNumber", "From", "CallFrom", "To", "CallTo", "Legs[0][Number]"):
        n = _last10(data.get(f, ""))
        if n and n in directory:
            agent_row, agent_num = directory[n], n
            break

    # The customer is the first number that is neither our ExoPhone nor the agent we just
    # identified, searched in the order most likely to hold the customer for this direction.
    # Note we exclude only *that* agent, not every agent: on an inbound call the caller is the
    # customer even if their number happens to also be in the agents table (staff calling in).
    order = (("From", "CallFrom", "To", "CallTo", "DialWhomNumber", "Legs[0][Number]") if is_inbound
             else ("To", "CallTo", "DialWhomNumber", "Legs[0][Number]", "From", "CallFrom"))
    customer = ""
    for f in order:
        raw = data.get(f, "")
        n = _last10(raw)
        if n and n != exophone and n != agent_num:
            customer = raw
            break

    return customer, agent_row


def build_csat_body(agent_name: str, token: str) -> str:
    """
    The exact SMS text. Must match the DLT-approved template character-for-character
    (only the agent name and the rating URL vary) or the operator rejects it at scrubbing.
    Kept separate from send_csat_sms so the caller can persist exactly what was sent.
    """
    rate_url = f"{APP_URL}/rate/{token}"
    return (
        f"Hi Chief, We hope our CS Executive {agent_name} was able to assist you and resolve your query. "
        f"We'd love to hear your honest feedback. Please rate your experience between 1–5 and share your feedback here: {rate_url}. Your feedback helps us improve. Team Nap Chief."
    )


def send_csat_sms(customer_number: str, body: str, token: str):
    """Send the CSAT SMS via Exotel. `body` comes from build_csat_body()."""
    url = f"https://{EXOTEL_SUBDOMAIN}/v1/Accounts/{EXOTEL_ACCOUNT_SID}/Sms/send.json"
    data = {
        "From": EXOTEL_SENDER_ID,
        "To": customer_number,
        "Body": body,
        # Exotel reports final delivery/scrubbing status here, minutes after the send.
        # The token rides along in the query string so we can match the callback to a row —
        # Exotel's callback payload shape isn't documented, so we don't rely on its fields.
        "StatusCallback": f"{APP_URL}/webhook/sms-status?token={token}",
    }
    if EXOTEL_DLT_ENTITY_ID:
        data["DltEntityId"] = EXOTEL_DLT_ENTITY_ID
    if EXOTEL_DLT_TEMPLATE_ID:
        data["DltTemplateId"] = EXOTEL_DLT_TEMPLATE_ID

    # Log what actually goes on the wire — a missing or quote-wrapped DltTemplateId, or a
    # non-ASCII body (which forces UCS-2 and doubles the segment count), is invisible otherwise.
    logger.info(
        "Sending SMS: To=%s From=%r DltEntityId=%r DltTemplateId=%r body_len=%d body_is_ascii=%s",
        customer_number, EXOTEL_SENDER_ID, EXOTEL_DLT_ENTITY_ID, EXOTEL_DLT_TEMPLATE_ID,
        len(body), body.isascii(),
    )

    resp = httpx.post(
        url,
        auth=(EXOTEL_API_KEY, EXOTEL_API_TOKEN),
        data=data,
        timeout=10,
    )
    if resp.is_error:
        logger.error("Exotel SMS API error %s: %s", resp.status_code, resp.text)
    resp.raise_for_status()

    result = resp.json()
    msg = result.get("SMSMessage") or {}
    logger.info(
        "Exotel accepted SMS: Sid=%s Status=%s DetailedStatus=%s SmsUnits=%s",
        msg.get("Sid"), msg.get("Status"), msg.get("DetailedStatus"), msg.get("SmsUnits"),
    )
    return result


# =============================================================================
# ROUTES
# =============================================================================

@app.get("/", response_class=HTMLResponse)
async def root():
    return "<h2>Nap Chief CSAT API is running.</h2>"


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)


@app.api_route("/webhook/exotel", methods=["GET", "POST"])
async def exotel_webhook(request: Request):
    """
    Exotel calls this endpoint when a call disconnects.
    Configure this URL in your Exotel app's 'Status Callback' field.
    Exotel sends this as a GET with query params (not a POST body).
    """
    if request.method == "POST":
        data = dict(await request.form())
    else:
        data = dict(request.query_params)

    call_status = data.get("DialCallStatus") or data.get("CallType") or data.get("Status", "")
    call_sid    = data.get("CallSid", "")
    direction   = data.get("Direction", "")
    # Exotel says 'incoming' on the status webhook but 'inbound' on the Calls API; anything
    # else (outbound-dial, outbound-api, ...) is an outbound call placed by our team.
    is_inbound  = direction.lower() in ("inbound", "incoming") or not direction
    call_type   = "inbound" if is_inbound else "outbound"

    logger.info("Webhook: direction=%r -> %s status=%r sid=%s", direction, call_type, call_status, call_sid)

    # Only trigger CSAT once the call actually finished.
    if call_status.lower() not in ("completed", "disconnected"):
        return JSONResponse({"status": "skipped", "reason": f"call not completed (status={call_status!r})"})

    # Talk-time gate. Inbound call flows send DialCallDuration, but an outbound payload may not
    # carry any duration field at all — so distinguish "explicitly zero" (unanswered, skip) from
    # "absent" (unknown, fall back to the status check above rather than silently dropping it).
    call_duration = None
    for k in ("DialCallDuration", "Legs[0][OnCallDuration]", "ConversationDuration", "Duration"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                call_duration = int(v)
                break
            except ValueError:
                continue
    if call_duration is not None and call_duration <= 0:
        return JSONResponse({"status": "skipped", "reason": "no agent talk-time (unanswered/failed call)"})

    customer_num, agent_row = resolve_parties(data, is_inbound)

    if not customer_num:
        logger.error("Could not identify the customer number (%s call). payload=%s", call_type, data)
        return JSONResponse({"status": "skipped", "reason": "could not identify customer number"}, status_code=200)

    if agent_row is None:
        # Better to send nothing than an SMS naming a number instead of a person. The payload is
        # logged so the missing agent can be added to the agents table.
        logger.error(
            "No agent matched for %s call — add them to the agents table. "
            "candidates=%s payload=%s",
            call_type,
            {k: data.get(k) for k in ("DialWhomNumber", "From", "To", "CallFrom", "CallTo")},
            data,
        )
        return JSONResponse({"status": "skipped", "reason": "agent not recognised"}, status_code=200)

    agent_name  = agent_row.get("name") or ""
    agent_email = agent_row.get("email") or data.get("AgentEmail", "")
    customer_name = data.get("CustomerName") or customer_num

    logger.info("Resolved %s call: customer=%s agent=%s", call_type, customer_num, agent_name)

    # Create unique token for this rating session
    token = str(uuid.uuid4())

    # Build the message before inserting, so the row records exactly what we tried to send
    # even if the send itself fails.
    sms_body = build_csat_body(agent_name, token)
    rate_url = f"{APP_URL}/rate/{token}"

    # Store pending CSAT record
    try:
        supabase.table("csat_responses").insert({
            "token": token,
            "call_sid": call_sid,
            "customer_number": customer_num,
            "customer_name": customer_name,
            "agent_name": agent_name,
            "agent_email": agent_email,
            "call_type": call_type,   # normalised "inbound"/"outbound" rather than Exotel's raw value
            "call_direction_raw": direction,   # what Exotel actually sent, e.g. "incoming"/"outbound-dial"
            "sms_body": sms_body,
            "rate_url": rate_url,
            "rating": None,
            "created_at": datetime.utcnow().isoformat(),
            "rated_at": None,
        }).execute()
    except Exception as e:
        logger.exception("Failed to insert csat_responses row")
        return JSONResponse({"status": "db_insert_failed", "error": str(e)}, status_code=500)

    # Send SMS
    try:
        result = send_csat_sms(customer_num, sms_body, token)
    except Exception as e:
        logger.exception("Failed to send CSAT SMS")
        return JSONResponse({"status": "sms_failed", "error": str(e), "token": token, "rate_url": rate_url}, status_code=500)

    # Record the Exotel message id (shown as "SMS Reference Id" in the Exotel dashboard) so the
    # delivery-status callback and manual lookups trace back to this row. Non-fatal: SMS is away.
    msg = result.get("SMSMessage") or {}
    sms_sid = msg.get("Sid")
    if sms_sid:
        try:
            supabase.table("csat_responses").update({
                "sms_sid": sms_sid,
                "sms_status": msg.get("Status"),
                "sms_units": msg.get("SmsUnits"),
                "sms_sent_at": datetime.utcnow().isoformat(),
            }).eq("token", token).execute()
        except Exception:
            logger.warning("Could not store sms_sid %s (are the columns missing?)", sms_sid, exc_info=True)

    return JSONResponse({"status": "ok", "token": token, "sms_sid": sms_sid, "call_type": call_type})


@app.api_route("/webhook/sms-status", methods=["GET", "POST"])
async def sms_status_webhook(request: Request):
    """
    Delivery-status callback for sent SMS (registered via the StatusCallback param).

    This is where DLT scrubbing failures surface: Exotel returns 200 OK at send time and
    the operator rejects the message minutes later, so the send path can never see it.
    Exotel does not document this callback's payload shape or HTTP method, so accept both
    verbs and log the payload verbatim rather than assuming field names.
    """
    if request.method == "POST":
        try:
            payload = dict(await request.form())
        except Exception:
            payload = {}
        if not payload:
            try:
                payload = await request.json()
            except Exception:
                payload = {}
    else:
        payload = dict(request.query_params)

    # The whole point of this route: get the real reason into the logs.
    logger.info("SMS status callback (%s): %s", request.method, payload)

    status          = payload.get("Status") or payload.get("SmsStatus") or ""
    detailed_status = payload.get("DetailedStatus") or payload.get("DetailedStatusCode") or ""
    sms_sid         = payload.get("SmsSid") or payload.get("Sid") or ""
    token           = request.query_params.get("token", "")

    if detailed_status and "FAIL" in str(detailed_status).upper():
        logger.error(
            "SMS DELIVERY FAILED: token=%s sid=%s status=%s detailed=%s full_payload=%s",
            token, sms_sid, status, detailed_status, payload,
        )

    # Persist whatever we learned, matching on token first (we put it in the callback URL)
    # and falling back to the Exotel message id. Non-fatal — logging above is the primary goal.
    if token or sms_sid:
        try:
            update = {}
            if status:
                update["sms_status"] = str(status)
            if detailed_status:
                update["sms_detailed_status"] = str(detailed_status)
            if update:
                q = supabase.table("csat_responses").update(update)
                q = q.eq("token", token) if token else q.eq("sms_sid", sms_sid)
                q.execute()
        except Exception:
            logger.warning("Could not persist SMS status for token=%s sid=%s", token, sms_sid, exc_info=True)

    return JSONResponse({"status": "received"})


@app.get("/rate/{token}", response_class=HTMLResponse)
async def rating_page(request: Request, token: str):
    """Customer-facing rating page."""
    result = supabase.table("csat_responses").select("*").eq("token", token).single().execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Invalid or expired link.")
    record = result.data
    if record.get("rating") is not None:
        return templates.TemplateResponse("already_rated.html", {"request": request, "record": record})
    return templates.TemplateResponse("rate.html", {"request": request, "record": record, "token": token})


@app.post("/rate/{token}", response_class=HTMLResponse)
async def submit_rating(request: Request, token: str, rating: int = Form(...), comment: str = Form("")):
    """Save the customer's rating and optional comment."""
    if rating not in range(1, 6):
        raise HTTPException(status_code=400, detail="Rating must be between 1 and 5.")

    result = supabase.table("csat_responses").select("rating").eq("token", token).single().execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Invalid token.")
    if result.data.get("rating") is not None:
        raise HTTPException(status_code=400, detail="Already rated.")

    supabase.table("csat_responses").update({
        "rating": rating,
        "comment": comment.strip() or None,
        "rated_at": datetime.utcnow().isoformat(),
    }).eq("token", token).execute()

    return templates.TemplateResponse("thank_you.html", {"request": request, "rating": rating})


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Admin dashboard showing all CSAT responses."""
    result = supabase.table("csat_responses").select("*").order("created_at", desc=True).limit(200).execute()
    records = result.data or []

    # Per-agent stats
    agent_stats = {}
    for r in records:
        email = r.get("agent_email", "unknown")
        if email not in agent_stats:
            agent_stats[email] = {"name": r.get("agent_name", email), "total": 0, "rated": 0, "sum": 0}
        agent_stats[email]["total"] += 1
        if r.get("rating"):
            agent_stats[email]["rated"] += 1
            agent_stats[email]["sum"] += r["rating"]

    for s in agent_stats.values():
        s["avg"] = round(s["sum"] / s["rated"], 2) if s["rated"] else None

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "records": records,
        "agent_stats": list(agent_stats.values()),
    })


@app.get("/api/responses")
async def api_responses():
    """JSON endpoint for all CSAT responses."""
    result = supabase.table("csat_responses").select("*").order("created_at", desc=True).execute()
    return result.data
