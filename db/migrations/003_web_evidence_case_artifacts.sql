-- Allow source-preserving public-intelligence records to be attached to cases.
-- Existing artifacts are unchanged.

BEGIN;

ALTER TABLE case_artifacts
    DROP CONSTRAINT IF EXISTS case_artifacts_artifact_type_check;

ALTER TABLE case_artifacts
    ADD CONSTRAINT case_artifacts_artifact_type_check
    CHECK (artifact_type IN (
        'trace_snapshot',
        'signal',
        'address_label',
        'note',
        'web_evidence'
    ));

COMMIT;
