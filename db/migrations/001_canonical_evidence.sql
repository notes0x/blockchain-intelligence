-- Canonical evidence and provenance storage.
-- Apply after db/schema.sql and db/cases_schema.sql.
-- This migration is additive and does not rewrite or delete existing records.

BEGIN;

CREATE TABLE IF NOT EXISTS evidence_records (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    evidence_type       VARCHAR(40) NOT NULL,
    source              VARCHAR(80) NOT NULL,
    status              VARCHAR(30) NOT NULL,
    chain               VARCHAR(32),
    address             VARCHAR(42),
    tx_hash             VARCHAR(128),
    source_url          TEXT,
    observed_at         TIMESTAMPTZ,
    retrieved_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fresh_until         TIMESTAMPTZ,
    content_hash        VARCHAR(128),
    extraction_method   VARCHAR(40),
    payload             JSONB NOT NULL DEFAULT '{}'::jsonb,
    notes               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    superseded_at       TIMESTAMPTZ,
    CONSTRAINT evidence_records_status_check CHECK (
        status IN (
            'verified',
            'reported',
            'derived',
            'analyst_confirmed',
            'analyst_rejected',
            'stale',
            'unavailable',
            'contradicted'
        )
    ),
    CONSTRAINT evidence_records_chain_address_check CHECK (
        (chain IS NULL AND address IS NULL)
        OR (chain IS NOT NULL AND address IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_evidence_records_subject
    ON evidence_records (chain, address, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_evidence_records_tx_hash
    ON evidence_records (tx_hash)
    WHERE tx_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_evidence_records_source_status
    ON evidence_records (source, status, retrieved_at DESC);
CREATE INDEX IF NOT EXISTS idx_evidence_records_content_hash
    ON evidence_records (content_hash)
    WHERE content_hash IS NOT NULL;

CREATE TABLE IF NOT EXISTS evidence_links (
    evidence_id         UUID NOT NULL REFERENCES evidence_records(id),
    result_type         VARCHAR(40) NOT NULL,
    result_id           VARCHAR(255) NOT NULL,
    role                VARCHAR(40) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (evidence_id, result_type, result_id, role)
);

CREATE INDEX IF NOT EXISTS idx_evidence_links_result
    ON evidence_links (result_type, result_id);

COMMENT ON TABLE evidence_records IS
    'Append-only source observations and derived evidence; never overwrite material history.';
COMMENT ON TABLE evidence_links IS
    'Associates evidence with investigation, trace, claim, or report results.';

COMMIT;
