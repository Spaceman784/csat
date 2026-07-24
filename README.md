# Nap Chief — CSAT Automation

## Setup Steps

### 1. Install dependencies
```bash
cd /Users/vallabhsumanth/Documents/Csat
pip install -r requirements.txt
```

### 2. Configure environment
```bash
cp .env.example .env
# Open .env and fill in all values
```

### 3. Set up Supabase
- Open your Supabase project → SQL Editor
- Paste and run the contents of `supabase_setup.sql`
- Update the two agent rows with real names and emails

### 4. Run the server
```bash
uvicorn main:app --reload --port 8000
```

### 5. Expose locally for testing (ngrok)
```bash
ngrok http 8000
# Copy the https URL → paste into .env as APP_URL
```

### 6. Configure Exotel webhook
- Go to Exotel Dashboard → Your App → Call Flow
- Set the **Status Callback URL** to:
  `https://your-app-url.com/webhook/exotel`
- Method: POST

---

## Endpoints

| Endpoint | Description |
|---|---|
| `POST /webhook/exotel` | Exotel calls this on call disconnect |
| `GET /rate/{token}` | Customer rating page |
| `POST /rate/{token}` | Submit rating |
| `GET /dashboard` | Admin CSAT dashboard |
| `GET /api/responses` | JSON of all responses |

---

## Flow
1. Call disconnects → Exotel hits `/webhook/exotel`
2. Backend identifies agent by email → creates unique token → inserts pending record in Supabase
3. SMS sent to customer with rating link
4. Customer opens link → rates 1–5 stars
5. Rating saved to Supabase
6. View all data at `/dashboard`
