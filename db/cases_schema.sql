-- db/cases_schema.sql
-- Phase 1 — Case object: bundles a trace, its signals, and labelled
-- addresses into a named investigation.
--
-- priority vocabulary: the active five-band UPPERCASE scheme used across
-- triage_alerts.py / auto_triage_worker.py / TriageTab.jsx / InvestigateTab.jsx.
-- (signal_events.severity was confirmed degenerate — only 'medium' present —
-- so it is NOT reused here.)
--
-- Run directly with psql (this codebase has no migration framework):
--   psql onchain_intel -f db/cases_schema.sql

-- ─────────────────────────────────────────────
-- CASES
-- A named investigation
-- ─────────────────────────────────────────────
CREATE TABLE cases (
    id              SERIAL PRIMARY KEY,
    title           TEXT NOT NULL,
    description     TEXT,
    seed_address    TEXT,
    seed_chain      TEXT,
    status          TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'awaiting_action', 'closed')),
    priority        TEXT NOT NULL DEFAULT 'REVIEW'
        CHECK (priority IN ('CRITICAL', 'HIGH', 'ELEVATED', 'REVIEW', 'LOW')),
    notes           TEXT,
    archived_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ─────────────────────────────────────────────
-- CASE_ARTIFACTS
-- Durable evidence and workflow snapshots attached to a case.
-- ─────────────────────────────────────────────
CREATE TABLE case_artifacts (
    id              SERIAL PRIMARY KEY,
    case_id         INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    artifact_type   TEXT NOT NULL
        CHECK (artifact_type IN (
            'trace_snapshot', 'signal', 'address_label', 'note', 'web_evidence',
            'monitor_alert', 'triage_result', 'investigation_result'
        )),
    ref_id          TEXT,
    payload         JSONB,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_case_artifacts_case_id ON case_artifacts(case_id);

-- ─────────────────────────────────────────────
-- CASE_AUDIT_EVENTS
-- Append-only history for case metadata and archive lifecycle changes.
-- ─────────────────────────────────────────────
CREATE TABLE case_audit_events (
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

CREATE INDEX idx_case_audit_events_case_created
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

CREATE TRIGGER case_audit_events_no_row_mutation
    BEFORE UPDATE OR DELETE ON case_audit_events
    FOR EACH ROW EXECUTE FUNCTION prevent_case_audit_event_mutation();

CREATE TRIGGER case_audit_events_no_truncate
    BEFORE TRUNCATE ON case_audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION prevent_case_audit_event_mutation();
