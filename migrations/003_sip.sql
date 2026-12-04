-- Additive: preserve web calls and the single recording/publication state machine.
ALTER TABLE anita_rooms.web_calls ADD COLUMN IF NOT EXISTS origin text NOT NULL DEFAULT 'web';
ALTER TABLE anita_rooms.web_calls ADD COLUMN IF NOT EXISTS transport_key text;
-- Native SIP identity is scoped to its room and may recur on simultaneous or
-- later calls. Preserve the original global uniqueness contract for web only.
CREATE UNIQUE INDEX IF NOT EXISTS web_participant_identity_unique
 ON anita_rooms.web_calls(participant_identity) WHERE origin='web';
ALTER TABLE anita_rooms.web_calls DROP CONSTRAINT IF EXISTS web_calls_participant_identity_key;
CREATE UNIQUE INDEX IF NOT EXISTS sip_transport_unique ON anita_rooms.web_calls(transport_key) WHERE transport_key IS NOT NULL;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='anita_call_origin') THEN
  ALTER TABLE anita_rooms.web_calls ADD CONSTRAINT anita_call_origin CHECK (origin IN ('web','sip'));
 END IF;
END $$;
-- Trusted signed-SIP join admission creates rooms explicitly while preserving
-- Server auto_create=false for every browser token, including old revoked calls.
CREATE TABLE IF NOT EXISTS anita_rooms.sip_join_intents (
 transport_key text PRIMARY KEY, room_name text NOT NULL UNIQUE,
 create_attempted boolean NOT NULL DEFAULT false, room_sid text,
 created_at timestamptz NOT NULL DEFAULT now()
);
