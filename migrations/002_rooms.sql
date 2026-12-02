CREATE SCHEMA IF NOT EXISTS anita_rooms;
CREATE TABLE IF NOT EXISTS anita_rooms.web_calls (
 call_id uuid PRIMARY KEY, owner text NOT NULL, intent uuid NOT NULL,
 room_name text NOT NULL UNIQUE, participant_identity text NOT NULL UNIQUE,
 state text NOT NULL DEFAULT 'preparing', cause text NOT NULL DEFAULT 'none',
 room_sid text UNIQUE, dispatch_id text UNIQUE, job_id text UNIQUE, claim_token uuid,
 conversation_id uuid UNIQUE, recording_id uuid UNIQUE, trace_id text,
 room_intent boolean NOT NULL DEFAULT false, dispatch_intent boolean NOT NULL DEFAULT false,
 agent_identity text, last_present timestamptz NOT NULL DEFAULT now(),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 tombstone boolean NOT NULL DEFAULT false, UNIQUE(owner,intent)
);
CREATE TABLE IF NOT EXISTS anita_rooms.recording_jobs (
 recording_id uuid PRIMARY KEY, call_id uuid NOT NULL UNIQUE REFERENCES anita_rooms.web_calls,
 egress_id text UNIQUE, start_intent boolean NOT NULL DEFAULT false,
 capture text NOT NULL DEFAULT 'starting', delivery text NOT NULL DEFAULT 'waiting_capture',
 cause text NOT NULL DEFAULT 'none', object_key text NOT NULL UNIQUE,
 terminal_status integer, expected_size bigint, ended_at bigint,
 lease_token uuid, lease_until timestamptz, cancelled boolean NOT NULL DEFAULT false,
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS anita_rooms.livekit_events (
 event_id text PRIMARY KEY, call_id uuid NOT NULL REFERENCES anita_rooms.web_calls,
 kind text NOT NULL, egress_id text, status integer, size bigint,
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE anita_rooms.web_calls ADD COLUMN IF NOT EXISTS agent_last_present timestamptz NOT NULL DEFAULT now();
ALTER TABLE anita_rooms.web_calls ADD COLUMN IF NOT EXISTS reservation_bytes bigint NOT NULL DEFAULT 0;
