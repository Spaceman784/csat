-- Run this in the Supabase SQL editor before deploying.
-- Adds columns for the SMS reference id, the exact message sent, delivery status,
-- and the raw Exotel call direction. Safe to re-run.

-- What we sent -------------------------------------------------------------
-- The exact SMS text, stored before the send so a failed send still leaves a record.
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_body            text;
-- The rating link inside that message (also derivable from token, kept for convenience).
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS rate_url            text;

-- Exotel's identifiers and outcome ----------------------------------------
-- Exotel's message id — shown as "SMS Reference Id" in the Exotel dashboard.
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_sid             text;
-- Status at submit time (queued/submitted), then overwritten by the status callback.
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_status          text;
-- Final operator verdict, e.g. DELIVERED_TO_HANDSET / FAILED_DLT_SCRUBBING_ERROR.
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_detailed_status text;
-- Billed SMS segments. 3 means GSM-7; 5-6 means the body went out as Unicode (2x cost).
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_units           int;
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_sent_at         timestamptz;

-- Call direction -----------------------------------------------------------
-- Exotel's raw value ("incoming", "outbound-dial", ...). The normalised
-- "inbound"/"outbound" goes in the existing call_type column.
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS call_direction_raw  text;

-- Reporting month ----------------------------------------------------------
-- Both columns are derived automatically from created_at, so they backfill existing rows
-- and can never drift out of sync with the timestamp.
--
-- created_at is stored in UTC; converting to IST before formatting means a call at
-- 02:00 IST on the 1st lands in the right month rather than the previous one.
-- The conversion must be to a plain timestamp first: to_char(timestamptz, ...) is only
-- STABLE (it depends on the session TimeZone) and Postgres rejects it in a generated
-- column, whereas `AT TIME ZONE '<literal>'` followed by to_char(timestamp, ...) is
-- IMMUTABLE and therefore allowed.
--
-- DROP first because ADD COLUMN IF NOT EXISTS would silently skip an existing column with
-- a different format. Safe: a generated column holds no original data, only derived values.
ALTER TABLE csat_responses DROP COLUMN IF EXISTS month;
ALTER TABLE csat_responses DROP COLUMN IF EXISTS month_key;

-- Display month: 'Jan', 'Feb', ... 'Dec'.
ALTER TABLE csat_responses
  ADD COLUMN month text
  GENERATED ALWAYS AS (to_char(created_at AT TIME ZONE 'Asia/Kolkata', 'Mon')) STORED;

-- Sort/group key: '2026-08'. Needed because 'Jan' alone carries no year, so grouping by
-- `month` across a year boundary would merge Jan 2026 with Jan 2027, and ordering by it
-- sorts alphabetically (Apr, Aug, Dec...) rather than chronologically.
ALTER TABLE csat_responses
  ADD COLUMN month_key text
  GENERATED ALWAYS AS (to_char(created_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM')) STORED;

-- Indexes ------------------------------------------------------------------
-- Used by the status callback when it can only match on the Exotel message id.
CREATE INDEX IF NOT EXISTS idx_csat_sms_sid   ON csat_responses(sms_sid);
-- For splitting dashboard stats by inbound vs outbound.
CREATE INDEX IF NOT EXISTS idx_csat_call_type ON csat_responses(call_type);
-- For month-wise reporting. Indexed on month_key since that is what you group/sort by.
CREATE INDEX IF NOT EXISTS idx_csat_month_key ON csat_responses(month_key);
