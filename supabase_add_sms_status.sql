-- Run this in the Supabase SQL editor before deploying the StatusCallback change.
-- Adds columns for tracking what Exotel/the operator did with each sent SMS.

ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_sid             text;
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_status          text;
ALTER TABLE csat_responses ADD COLUMN IF NOT EXISTS sms_detailed_status text;

-- Used by the status callback when it can only match on the Exotel message id.
CREATE INDEX IF NOT EXISTS idx_csat_sms_sid ON csat_responses(sms_sid);
