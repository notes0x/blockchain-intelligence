-- Append-only analyst feedback for signal-quality calibration.

BEGIN;

CREATE TABLE IF NOT EXISTS signal_reviews (
    id              SERIAL       PRIMARY KEY,
    signal_id       INTEGER      NOT NULL REFERENCES signal_events(id) ON DELETE RESTRICT,
    disposition     VARCHAR(20)  NOT NULL CHECK (disposition IN ('useful', 'noisy')),
    reviewer        VARCHAR(120) NOT NULL DEFAULT 'local_analyst',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_signal_reviews_latest
    ON signal_reviews(signal_id, created_at DESC, id DESC);

COMMENT ON TABLE signal_reviews IS
    'Append-only analyst usefulness/noise feedback for signal calibration; feedback does not modify signal scores.';

COMMIT;
