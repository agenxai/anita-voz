CREATE TABLE IF NOT EXISTS history_migrations (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS history_tombstones (conversation_id uuid PRIMARY KEY, purged_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS conversations (
 id uuid PRIMARY KEY, started_at timestamptz NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
 lifecycle text NOT NULL DEFAULT 'active', capture text NOT NULL DEFAULT 'pending',
 storage text NOT NULL DEFAULT 'pending', last_ack bigint NOT NULL DEFAULT 0,
 owner jsonb NOT NULL DEFAULT '{}', metadata jsonb NOT NULL DEFAULT '{}', final jsonb NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS conversation_events (
 event_id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 source_key text NOT NULL, received_seq bigint NOT NULL, received_at timestamptz NOT NULL,
 kind text NOT NULL, payload jsonb NOT NULL, schema_version integer NOT NULL,
 UNIQUE(conversation_id, source_key)
);
CREATE TABLE IF NOT EXISTS conversation_turns (
 conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 source_item_id text NOT NULL, received_seq bigint NOT NULL, data jsonb NOT NULL,
 PRIMARY KEY(conversation_id, source_item_id)
);
CREATE TABLE IF NOT EXISTS tool_executions (
 conversation_id uuid NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 tool_call_id text NOT NULL, received_seq bigint NOT NULL, data jsonb NOT NULL,
 PRIMARY KEY(conversation_id, tool_call_id)
);
CREATE INDEX IF NOT EXISTS conversations_started ON conversations(started_at DESC, id DESC);
INSERT INTO history_migrations(version) VALUES(1) ON CONFLICT DO NOTHING;
