-- Make address identity chain-aware while preserving every existing record.
-- Existing address rows already have a chain column; pre-migration rows with
-- no explicit chain are assigned to the schema's Ethereum default.

BEGIN;

ALTER TABLE addresses
    ADD COLUMN IF NOT EXISTS chain VARCHAR(20) DEFAULT 'ethereum';

UPDATE addresses
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));

ALTER TABLE addresses
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;

ALTER TABLE address_labels
    ADD COLUMN IF NOT EXISTS chain VARCHAR(20) DEFAULT 'ethereum';

UPDATE address_labels AS labels
SET chain = addresses.chain
FROM addresses
WHERE labels.address = addresses.address
  AND labels.chain = 'ethereum'
  AND NOT EXISTS (
      SELECT 1
      FROM addresses AS ethereum_address
      WHERE ethereum_address.address = labels.address
        AND ethereum_address.chain = 'ethereum'
  );

UPDATE address_labels
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));

ALTER TABLE address_labels
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;

ALTER TABLE enrichment_jobs
    ADD COLUMN IF NOT EXISTS chain VARCHAR(20) DEFAULT 'ethereum';

UPDATE enrichment_jobs AS jobs
SET chain = addresses.chain
FROM addresses
WHERE jobs.address = addresses.address
  AND jobs.chain = 'ethereum'
  AND NOT EXISTS (
      SELECT 1
      FROM addresses AS ethereum_address
      WHERE ethereum_address.address = jobs.address
        AND ethereum_address.chain = 'ethereum'
  );

UPDATE enrichment_jobs
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));

ALTER TABLE enrichment_jobs
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;

ALTER TABLE signal_events
    ADD COLUMN IF NOT EXISTS chain VARCHAR(20) DEFAULT 'ethereum';

UPDATE signal_events
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));

ALTER TABLE signal_events
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;

ALTER TABLE entity_activity_log
    ADD COLUMN IF NOT EXISTS chain VARCHAR(20) DEFAULT 'ethereum';

UPDATE entity_activity_log AS activity
SET chain = addresses.chain
FROM addresses
WHERE activity.address = addresses.address
  AND activity.chain = 'ethereum'
  AND NOT EXISTS (
      SELECT 1
      FROM addresses AS ethereum_address
      WHERE ethereum_address.address = activity.address
        AND ethereum_address.chain = 'ethereum'
  );

UPDATE entity_activity_log
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));

ALTER TABLE entity_activity_log
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;

-- Replace the legacy address-only relationship with chain/address identity.
ALTER TABLE address_labels
    DROP CONSTRAINT IF EXISTS address_labels_address_fkey;
ALTER TABLE address_labels
    DROP CONSTRAINT IF EXISTS address_labels_chain_address_fkey;
ALTER TABLE addresses
    DROP CONSTRAINT IF EXISTS addresses_pkey;
ALTER TABLE addresses
    ADD CONSTRAINT addresses_pkey PRIMARY KEY (chain, address);
ALTER TABLE address_labels
    ADD CONSTRAINT address_labels_chain_address_fkey
    FOREIGN KEY (chain, address)
    REFERENCES addresses (chain, address)
    ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS idx_addresses_address_chain
    ON addresses (address, chain);
DROP INDEX IF EXISTS idx_labels_address;
CREATE INDEX idx_labels_address
    ON address_labels (chain, address);
CREATE INDEX IF NOT EXISTS idx_enrichment_jobs_chain_address
    ON enrichment_jobs (chain, address);

ALTER TABLE signal_events
    DROP CONSTRAINT IF EXISTS signal_events_tx_hash_unique;
ALTER TABLE signal_events
    DROP CONSTRAINT IF EXISTS signal_events_chain_tx_hash_unique;
ALTER TABLE signal_events
    ADD CONSTRAINT signal_events_chain_tx_hash_unique UNIQUE (chain, tx_hash);

ALTER TABLE entity_activity_log
    DROP CONSTRAINT IF EXISTS entity_activity_log_addr_action_tx_unique;
ALTER TABLE entity_activity_log
    DROP CONSTRAINT IF EXISTS entity_activity_log_chain_addr_action_tx_unique;
ALTER TABLE entity_activity_log
    ADD CONSTRAINT entity_activity_log_chain_addr_action_tx_unique
    UNIQUE (chain, address, action_type, tx_hash);

-- Reference registries also carry chain metadata; allow the same contract
-- address to be represented independently on multiple networks.
UPDATE dex_contracts
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));
ALTER TABLE dex_contracts
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;
ALTER TABLE dex_contracts
    DROP CONSTRAINT IF EXISTS dex_contracts_pkey;
ALTER TABLE dex_contracts
    ADD CONSTRAINT dex_contracts_pkey PRIMARY KEY (chain, address);

UPDATE cex_wallets
SET chain = LOWER(COALESCE(NULLIF(BTRIM(chain), ''), 'ethereum'));
ALTER TABLE cex_wallets
    ALTER COLUMN chain SET DEFAULT 'ethereum',
    ALTER COLUMN chain SET NOT NULL;
ALTER TABLE cex_wallets
    DROP CONSTRAINT IF EXISTS cex_wallets_pkey;
ALTER TABLE cex_wallets
    ADD CONSTRAINT cex_wallets_pkey PRIMARY KEY (chain, address);

COMMENT ON TABLE addresses IS
    'Address identity is the chain/address pair; identical EVM addresses on different chains are distinct records.';

COMMIT;
