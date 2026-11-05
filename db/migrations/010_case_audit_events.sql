-- Preserve case creation, metadata edits, and archive lifecycle events.
-- Existing cases remain intact and use the legacy timeline fallback.

BEGIN;

CREATE TABLE IF NOT EXISTS case_audit_events (
    id          BIGSERIAL PRIMARY KEY,
    case_id     INTEGER NOT NULL REFERENCES cases(id) ON DELETE RESTRICT,
    event_type  TEXT NOT NULL CHECK (
        event_type IN (
            'case_created',
            'case_metadata_updated',
            'case_archived',
            'case_restored'
        )
    ),
    actor       TEXT NOT NULL DEFAULT 'local_analyst',
    details     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_case_audit_events_case_created
    ON case_audit_events(case_id, created_at, id);

CREATE OR REPLACE FUNCTION prevent_case_audit_event_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'case audit events are append-only';
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS case_audit_events_no_row_mutation ON case_audit_events;
CREATE TRIGGER case_audit_events_no_row_mutation
    BEFORE UPDATE OR DELETE ON case_audit_events
    FOR EACH ROW EXECUTE FUNCTION prevent_case_audit_event_mutation();

DROP TRIGGER IF EXISTS case_audit_events_no_truncate ON case_audit_events;
CREATE TRIGGER case_audit_events_no_truncate
    BEFORE TRUNCATE ON case_audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION prevent_case_audit_event_mutation();

COMMIT;
