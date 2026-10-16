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
