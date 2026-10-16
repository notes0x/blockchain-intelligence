-- Allow case snapshots from the monitor, triage, and investigation surfaces.
-- Existing artifact rows and legacy artifact types are retained.
ALTER TABLE case_artifacts
    DROP CONSTRAINT IF EXISTS case_artifacts_artifact_type_check;

ALTER TABLE case_artifacts
    ADD CONSTRAINT case_artifacts_artifact_type_check
    CHECK (artifact_type IN (
        'trace_snapshot', 'signal', 'address_label', 'note', 'web_evidence',
        'monitor_alert', 'triage_result', 'investigation_result'
    ));
