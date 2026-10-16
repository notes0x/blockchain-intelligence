-- db/schema.sql

-- Enable useful extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";  -- for fuzzy label search

-- ─────────────────────────────────────────────
-- ENTITIES
-- The real-world actor behind one or more addresses
-- ─────────────────────────────────────────────
CREATE TABLE entities (
    id                  SERIAL PRIMARY KEY,
    name                VARCHAR(255) NOT NULL,
    entity_type         VARCHAR(50)  NOT NULL DEFAULT 'unknown',
    -- ENUM values: exchange, market_maker, institution, whale, 
    --              protocol, fund, retail, unknown
    description         TEXT,
    is_confirmed        BOOLEAN      DEFAULT FALSE,   -- human-confirmed identity
    confidence          NUMERIC(3,2) DEFAULT 0.50     CHECK (confidence BETWEEN 0 AND 1),
    twitter_handle      VARCHAR(100),
    website             VARCHAR(255),
    arkham_entity_id    VARCHAR(100),                 -- Arkham's internal entity ID if known
    notes               TEXT,                         -- investigator freeform
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  DEFAULT NOW()
);

CREATE INDEX idx_entities_name ON entities USING gin(name gin_trgm_ops);
CREATE INDEX idx_entities_type ON entities(entity_type);

-- ─────────────────────────────────────────────
-- ADDRESSES
-- Every address ever surfaced by the system
-- ─────────────────────────────────────────────
CREATE TABLE addresses (
    address             VARCHAR(42)  NOT NULL,        -- lowercase hex
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    entity_id           INTEGER      REFERENCES entities(id) ON DELETE SET NULL,
    best_label          VARCHAR(255),                 -- current best known label
    best_label_source   VARCHAR(50),                  -- dune, etherscan, arkham, investigator
    address_type        VARCHAR(50)  DEFAULT 'unknown',
    -- ENUM: hot_wallet, deposit_wallet, cold_storage, 
    --       contract, multisig, unknown
    confidence          NUMERIC(3,2) DEFAULT 0.50,
    is_cex_wallet       BOOLEAN      DEFAULT FALSE,
    is_dex_contract     BOOLEAN      DEFAULT FALSE,
    is_defi_contract    BOOLEAN      DEFAULT FALSE,
    enriched_at         TIMESTAMPTZ,                  -- NULL = never enriched
    needs_review        BOOLEAN      DEFAULT TRUE,    -- flag for manual investigator queue
    first_seen_at       TIMESTAMPTZ  DEFAULT NOW(),
    last_active_at      TIMESTAMPTZ,
    notes               TEXT,
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  DEFAULT NOW(),
    PRIMARY KEY (chain, address)
);

CREATE INDEX idx_addresses_entity   ON addresses(entity_id);
CREATE INDEX idx_addresses_type     ON addresses(address_type);
CREATE INDEX idx_addresses_review   ON addresses(needs_review) WHERE needs_review = TRUE;
CREATE INDEX idx_addresses_label    ON addresses USING gin(best_label gin_trgm_ops);

-- ─────────────────────────────────────────────
-- ADDRESS LABELS
-- All labels from all sources. Never deleted, only superseded.
-- ─────────────────────────────────────────────
CREATE TABLE address_labels (
    id                  SERIAL       PRIMARY KEY,
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    address             VARCHAR(42)  NOT NULL,
    label               VARCHAR(255) NOT NULL,
    source              VARCHAR(50)  NOT NULL,
    -- ENUM: dune, etherscan, arkham, ofac, investigator, inferred
    category            VARCHAR(50),
    -- ENUM: exchange, defi, institutional, whale, mixer, protocol, other
    confidence          NUMERIC(3,2) DEFAULT 0.50,
    source_url          TEXT,
    is_active           BOOLEAN      DEFAULT TRUE,
    raw_response        JSONB,                        -- store full API response
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    FOREIGN KEY (chain, address) REFERENCES addresses(chain, address) ON DELETE CASCADE
);

CREATE INDEX idx_labels_address ON address_labels(chain, address);
CREATE INDEX idx_labels_source  ON address_labels(source);
CREATE INDEX idx_labels_active  ON address_labels(address) WHERE is_active = TRUE;

-- ─────────────────────────────────────────────
-- ENTITY POSITIONS
-- Running token holdings per entity — enables P&L tweets
-- ─────────────────────────────────────────────
CREATE TABLE entity_positions (
    id                  SERIAL       PRIMARY KEY,
    entity_id           INTEGER      NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    token_symbol        VARCHAR(20)  NOT NULL,
    token_address       VARCHAR(42),
    chain               VARCHAR(20)  DEFAULT 'ethereum',
    total_received      NUMERIC(30,8) DEFAULT 0,
    total_sent          NUMERIC(30,8) DEFAULT 0,
    -- net_holdings = total_received - total_sent (computed in queries, not stored)
    total_cost_usd      NUMERIC(20,2) DEFAULT 0,      -- sum of USD value on all buys
    total_proceeds_usd  NUMERIC(20,2) DEFAULT 0,      -- sum of USD value on all sells
    avg_buy_price_usd   NUMERIC(20,8),                -- updated on each receive
    tx_count            INTEGER      DEFAULT 0,
    first_tx_at         TIMESTAMPTZ,
    last_tx_at          TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ  DEFAULT NOW(),
    UNIQUE (entity_id, token_symbol, chain)
);

CREATE INDEX idx_positions_entity ON entity_positions(entity_id);
CREATE INDEX idx_positions_token  ON entity_positions(token_symbol);

-- ─────────────────────────────────────────────
-- SIGNAL EVENTS
-- Every detected flow event — the content pipeline queue
-- ─────────────────────────────────────────────
CREATE TABLE signal_events (
    id                  SERIAL       PRIMARY KEY,
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    
    -- Pattern classification
    pattern_type        VARCHAR(50)  NOT NULL,
    -- VALUES: cex_withdrawal_hold, cex_to_cex, cex_dex_hold,
    --         cex_dex_cex, cex_defi, accumulation_series, dormant_activation
    severity            VARCHAR(20)  DEFAULT 'medium',
    -- VALUES: low, medium, high, critical
    score               INTEGER      DEFAULT 0,       -- signal scorer output (0-100)
    
    -- Core transaction data
    tx_hash             VARCHAR(66),
    block_time          TIMESTAMPTZ,
    from_address        VARCHAR(42),
    to_address          VARCHAR(42),
    token_symbol        VARCHAR(20),
    amount              NUMERIC(30,8),
    amount_usd          NUMERIC(20,2),
    
    -- For multi-step patterns (DEX swap, DeFi deposit etc)
    sequence_json       JSONB,                        -- array of tx steps in the pattern
    
    -- Entity resolution at time of detection
    from_entity_id      INTEGER      REFERENCES entities(id),
    to_entity_id        INTEGER      REFERENCES entities(id),
    from_entity_name    VARCHAR(255),                 -- denormalized for fast reads
    to_entity_name      VARCHAR(255),
    
    -- Context assembled for Claude
    context_json        JSONB,                        -- full structured context blob
    
    -- Content pipeline
    tweet_draft         TEXT,
    tweet_status        VARCHAR(20)  DEFAULT 'pending',
    -- VALUES: pending, drafted, approved, published, rejected, needs_data
    rejection_reason    TEXT,
    published_at        TIMESTAMPTZ,
    published_url       TEXT,                         -- Twitter/X URL after publish
    
    -- Discovery metadata
    discovery_source    VARCHAR(50)  DEFAULT 'dune',
    dune_query_id       VARCHAR(50),
    
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  DEFAULT NOW(),

    -- One signal per transaction per chain.
    CONSTRAINT signal_events_chain_tx_hash_unique UNIQUE (chain, tx_hash)
);

CREATE INDEX idx_signals_status    ON signal_events(tweet_status);
CREATE INDEX idx_signals_pattern   ON signal_events(pattern_type);
CREATE INDEX idx_signals_score     ON signal_events(score DESC);
CREATE INDEX idx_signals_block     ON signal_events(block_time DESC);
CREATE INDEX idx_signals_entity_from ON signal_events(from_entity_id);
CREATE INDEX idx_signals_entity_to   ON signal_events(to_entity_id);

-- ─────────────────────────────────────────────
-- SIGNAL ANALYST FEEDBACK
-- Append-only usefulness assessments for signal calibration
-- ─────────────────────────────────────────────
CREATE TABLE signal_reviews (
    id              SERIAL       PRIMARY KEY,
    signal_id       INTEGER      NOT NULL REFERENCES signal_events(id) ON DELETE RESTRICT,
    disposition     VARCHAR(20)  NOT NULL CHECK (disposition IN ('useful', 'noisy')),
    reviewer        VARCHAR(120) NOT NULL DEFAULT 'local_analyst',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_signal_reviews_latest
    ON signal_reviews(signal_id, created_at DESC, id DESC);

-- ─────────────────────────────────────────────
-- SIGNAL DRAFT WORKFLOW
-- Append-only analyst review and external publication history
-- ─────────────────────────────────────────────
CREATE TABLE signal_workflow_events (
    id              BIGSERIAL PRIMARY KEY,
    signal_id       INTEGER NOT NULL,
    chain           VARCHAR(20) NOT NULL DEFAULT 'ethereum',
    event_type      VARCHAR(30) NOT NULL CHECK (
                        event_type IN (
                            'draft_generated', 'draft_saved', 'approved',
                            'rejected', 'publication_recorded'
                        )
                    ),
    actor           VARCHAR(120) NOT NULL DEFAULT 'local_analyst',
    draft_snapshot  TEXT,
    evidence_json   JSONB NOT NULL DEFAULT '[]'::jsonb,
    details_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_signal_workflow_events_latest
    ON signal_workflow_events(chain, signal_id, created_at DESC, id DESC);

-- ─────────────────────────────────────────────
-- ENTITY ACTIVITY LOG  
-- Permanent record of all entity actions
-- Enables: "entity has been accumulating since X" statements
-- ─────────────────────────────────────────────
CREATE TABLE entity_activity_log (
    id                  SERIAL       PRIMARY KEY,
    entity_id           INTEGER      REFERENCES entities(id),   -- nullable: entity linkage is optional metadata
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    address             VARCHAR(42),
    action_type         VARCHAR(50)  NOT NULL,
    -- VALUES: cex_withdrawal, cex_deposit, dex_swap_in, dex_swap_out,
    --         defi_deposit, defi_withdraw, transfer_in, transfer_out, bridge
    token_symbol        VARCHAR(20),
    amount              NUMERIC(30,8),
    amount_usd          NUMERIC(20,2),
    price_usd           NUMERIC(20,8),                -- token price at time of tx
    counterparty_label  VARCHAR(255),                 -- "Binance", "Uniswap V3", etc
    counterparty_address VARCHAR(42),
    tx_hash             VARCHAR(66),
    block_time          TIMESTAMPTZ,
    signal_event_id     INTEGER      REFERENCES signal_events(id),
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    CONSTRAINT entity_activity_log_chain_addr_action_tx_unique
        UNIQUE (chain, address, action_type, tx_hash)
);

CREATE INDEX idx_activity_entity   ON entity_activity_log(entity_id);
CREATE INDEX idx_activity_type     ON entity_activity_log(action_type);
CREATE INDEX idx_activity_block    ON entity_activity_log(block_time DESC);
CREATE INDEX idx_activity_token    ON entity_activity_log(token_symbol);

-- ─────────────────────────────────────────────
-- KNOWN DEX CONTRACTS
-- Reference table for DEX detection in flow classifier
-- ─────────────────────────────────────────────
CREATE TABLE dex_contracts (
    address             VARCHAR(42)  NOT NULL,
    name                VARCHAR(100) NOT NULL,        -- "Uniswap V3 Router", "Sushiswap Router"
    protocol            VARCHAR(50)  NOT NULL,        -- "uniswap", "sushiswap", "curve" etc
    version             VARCHAR(20),
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    is_active           BOOLEAN      DEFAULT TRUE,
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    PRIMARY KEY (chain, address)
);

-- ─────────────────────────────────────────────
-- KNOWN CEX WALLETS  
-- Reference table for CEX detection (supplements Dune labels)
-- ─────────────────────────────────────────────
CREATE TABLE cex_wallets (
    address             VARCHAR(42)  NOT NULL,
    exchange_name       VARCHAR(100) NOT NULL,        -- "Binance", "Coinbase" etc
    wallet_label        VARCHAR(255),                 -- "Binance Hot Wallet 1"
    wallet_type         VARCHAR(50)  DEFAULT 'hot_wallet',
    -- VALUES: hot_wallet, cold_wallet, deposit_wallet, fee_wallet
    source              VARCHAR(50)  DEFAULT 'dune',
    confidence          NUMERIC(3,2) DEFAULT 0.90,
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    is_active           BOOLEAN      DEFAULT TRUE,
    created_at          TIMESTAMPTZ  DEFAULT NOW(),
    PRIMARY KEY (chain, address)
);

CREATE INDEX idx_cex_exchange ON cex_wallets(exchange_name);

-- ─────────────────────────────────────────────
-- ENRICHMENT JOBS
-- Queue and status tracking for address enrichment
-- ─────────────────────────────────────────────
CREATE TABLE enrichment_jobs (
    id                  SERIAL       PRIMARY KEY,
    chain               VARCHAR(20)  NOT NULL DEFAULT 'ethereum',
    address             VARCHAR(42)  NOT NULL,
    status              VARCHAR(20)  DEFAULT 'queued',
    -- VALUES: queued, running, completed, failed, skipped
    sources_completed   TEXT[]       DEFAULT '{}',    -- which APIs have responded
    sources_failed      TEXT[]       DEFAULT '{}',
    error_message       TEXT,
    priority            INTEGER      DEFAULT 5,       -- 1=highest, 10=lowest
    triggered_by        VARCHAR(100),                 -- which signal/query triggered this
    queued_at           TIMESTAMPTZ  DEFAULT NOW(),
    started_at          TIMESTAMPTZ,
    completed_at        TIMESTAMPTZ
);

CREATE INDEX idx_enrichment_status   ON enrichment_jobs(status);
CREATE INDEX idx_enrichment_address  ON enrichment_jobs(address);
CREATE INDEX idx_enrichment_priority ON enrichment_jobs(priority, queued_at);

-- ─────────────────────────────────────────────
-- AUTO-UPDATE TIMESTAMPS
-- ─────────────────────────────────────────────
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_entities_updated_at
    BEFORE UPDATE ON entities
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER trg_addresses_updated_at
    BEFORE UPDATE ON addresses
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER trg_signals_updated_at
    BEFORE UPDATE ON signal_events
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER trg_positions_updated_at
    BEFORE UPDATE ON entity_positions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();
