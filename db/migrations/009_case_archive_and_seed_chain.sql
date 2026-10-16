-- Add reversible case archiving and preserve the seed wallet's chain identity.
ALTER TABLE cases
    ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS seed_chain TEXT;
