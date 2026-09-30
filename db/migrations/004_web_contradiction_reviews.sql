-- Append-only analyst decisions on AI-flagged public-source pairs.
-- Apply after 001_canonical_evidence.sql and db/cases_schema.sql.

BEGIN;

CREATE TABLE IF NOT EXISTS evidence_contradiction_reviews (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    chain           VARCHAR(32) NOT NULL,
    address         VARCHAR(42) NOT NULL,
    evidence_a      UUID NOT NULL REFERENCES evidence_records(id),
    evidence_b      UUID NOT NULL REFERENCES evidence_records(id),
    disposition     VARCHAR(40) NOT NULL,
    result_id       VARCHAR(255),
    case_id         INTEGER REFERENCES cases(id),
    reviewer        VARCHAR(120) NOT NULL DEFAULT 'local_analyst',
    notes           TEXT,
    reviewed_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT evidence_contradiction_reviews_distinct_sources
        CHECK (evidence_a < evidence_b),
    CONSTRAINT evidence_contradiction_reviews_disposition_check
        CHECK (disposition IN (
            'possible_contradiction_confirmed',
            'not_a_contradiction',
            'needs_follow_up'
        ))
);

CREATE INDEX IF NOT EXISTS idx_evidence_contradiction_reviews_pair
    ON evidence_contradiction_reviews
        (chain, address, evidence_a, evidence_b, reviewed_at DESC);

COMMENT ON TABLE evidence_contradiction_reviews IS
    'Append-only analyst decisions on source pairs flagged as possible contradictions; does not alter claims or entity labels.';

COMMIT;
