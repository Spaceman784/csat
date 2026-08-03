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

-- Indexes ------------------------------------------------------------------
-- Used by the status callback when it can only match on the Exotel message id.
CREATE INDEX IF NOT EXISTS idx_csat_sms_sid   ON csat_responses(sms_sid);
-- For splitting dashboard stats by inbound vs outbound.
CREATE INDEX IF NOT EXISTS idx_csat_call_type ON csat_responses(call_type);
