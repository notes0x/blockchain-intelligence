BEGIN;

CREATE TABLE IF NOT EXISTS signal_workflow_events (
    id              BIGSERIAL PRIMARY KEY,
    signal_id       INTEGER NOT NULL,
    chain           VARCHAR(20) NOT NULL DEFAULT 'ethereum',
    event_type      VARCHAR(30) NOT NULL CHECK (
                        event_type IN (
                            'draft_generated', 'draft_saved', 'approved',
                            'rejected', 'publication_recorded'
                        )
                    ),
    actor           VARCHAR(120) NOT NULL DEFAULT 'local_analyst',
    draft_snapshot  TEXT,
    evidence_json   JSONB NOT NULL DEFAULT '[]'::jsonb,
    details_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_signal_workflow_events_latest
    ON signal_workflow_events(chain, signal_id, created_at DESC, id DESC);

COMMIT;
