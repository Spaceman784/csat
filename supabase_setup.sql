-- Run this in your Supabase SQL editor

-- Table to store agent details (email → name mapping)
CREATE TABLE IF NOT EXISTS agents (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email      text UNIQUE NOT NULL,
  name       text NOT NULL,
  created_at timestamptz DEFAULT now()
);

-- Insert your two agents (update names/emails)
INSERT INTO agents (email, name) VALUES
  ('agent1@napchief.com', 'Agent One Name'),
  ('agent2@napchief.com', 'Agent Two Name')
ON CONFLICT (email) DO NOTHING;

-- Table to store all CSAT responses
CREATE TABLE IF NOT EXISTS csat_responses (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  token           text UNIQUE NOT NULL,
  call_sid        text,
  customer_number text,
  customer_name   text,
  agent_name      text,
  agent_email     text,
  call_type       text,
  rating          int CHECK (rating BETWEEN 1 AND 5),
  comment         text,
  created_at      timestamptz,
  rated_at        timestamptz
);

-- Index for fast token lookups
CREATE INDEX IF NOT EXISTS idx_csat_token ON csat_responses(token);

-- Index for agent queries
CREATE INDEX IF NOT EXISTS idx_csat_agent_email ON csat_responses(agent_email);
