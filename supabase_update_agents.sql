-- Run this in Supabase SQL editor to add phone-based agent lookup and load real agent data.
-- (Incremental update on top of supabase_setup.sql — safe to run once.)

ALTER TABLE agents ADD COLUMN IF NOT EXISTS phone text;

CREATE INDEX IF NOT EXISTS idx_agents_phone ON agents(phone);

-- Remove placeholder rows from initial setup
DELETE FROM agents WHERE email IN ('agent1@napchief.com', 'agent2@napchief.com');

-- Real agents (from Exotel Dashboard > My co-workers)
INSERT INTO agents (email, name, phone) VALUES
  ('ritik@napchief.com',       'Ritik Rajpurohit',      '08925959803'),
  ('ayyan@napchief.com',       'Ayyan Deshmukh',        '09137386290'),
  ('arjun@napchief.com',       'Arjun Paleja',          '09619899772'),
  ('shreyaoak@napchief.com',   'Shreya Oak',            '09302855784'),
  ('uruj@napchief.com',        'Uruj Ansari',           '08925959801'),
  ('vallabh@napchief.com',     'Vallabh Sumanth',       '08879735299'),
  ('anushka@napchief.com',     'Anushka Manitripathi',  '08097012720')
ON CONFLICT (email) DO UPDATE SET
  name  = EXCLUDED.name,
  phone = EXCLUDED.phone;
