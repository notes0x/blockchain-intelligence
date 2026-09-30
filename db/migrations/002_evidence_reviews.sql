-- Append-only analyst dispositions for evidence records.
-- Apply after db/migrations/001_canonical_evidence.sql.

BEGIN;

CREATE TABLE IF NOT EXISTS evidence_reviews (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    evidence_id     UUID NOT NULL REFERENCES evidence_records(id),
    disposition     VARCHAR(24) NOT NULL,
    reviewer        VARCHAR(120) NOT NULL DEFAULT 'local_analyst',
    notes           TEXT,
    reviewed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT evidence_reviews_disposition_check CHECK (
        disposition IN ('relevant', 'not_relevant', 'needs_follow_up')
    )
);

CREATE INDEX IF NOT EXISTS idx_evidence_reviews_evidence
    ON evidence_reviews (evidence_id, reviewed_at DESC);

COMMENT ON TABLE evidence_reviews IS
    'Append-only analyst relevance decisions; never automatically changes address labels or entity resolution.';

COMMIT;
