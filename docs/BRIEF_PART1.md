# Onchain Intelligence Platform — Agent Build Brief

## READ THIS FIRST

You are building a **professional onchain intelligence platform** for a blockchain investigator and content creator. The goal is to monitor exchange flows, maintain a database of known entities, detect significant onchain signals, and generate Lookonchain-style tweet drafts automatically.

### What Already Exists (DO NOT REBUILD)

The developer already has two working tools in a separate project:

- `wallet_investigator.py` — deep single-wallet investigation (transaction history, protocol interactions, label lookup)
- `multi_hop_trace.py` — multi-hop fund flow tracing (A → B → C → exchange path logic)

**Your job is to build around these, not replace them.** This system calls them as subprocesses/imports when needed. Do not rewrite fund tracing or single-wallet investigation logic.

---

## What You Are Building

A system with three core layers:

```
[Dune Analytics Discovery] 
          ↓
[Flow Pattern Classifier]        ← You build this
          ↓
[Entity Intelligence Store]      ← You build this  
          ↓
[Signal Engine + Tweet Generator] ← You build this
```

### Primary Output

Lookonchain-style tweet drafts like:

> "7 Siblings bought the dip yesterday, purchasing 32,919 $ETH ($58M) at $1,762, and is now sitting on a loss of $2.8M."

> "Whale 0x466a deposited 20,000 $ETH into #Aave, borrowed 34M $USDT to buy 20,201 $ETH at $1,683."

> "Forward Industries, down nearly $1.13B on $SOL, deposited 455,784 $SOL ($31.87M) to Coinbase Prime after a month of inactivity."

Every tweet is backed by real verified onchain data stored in the intelligence database. No speculation without data.

---

## Technology Stack

| Component | Technology | Reason |
|-----------|-----------|--------|
| Database | PostgreSQL 15+ | Relational entity resolution, JSONB for flexible data |
| Language | Python 3.11+ | Existing codebase is Python |
| ORM/DB | psycopg2 + raw SQL (no ORM) | Full SQL control needed for complex queries |
| Config | python-dotenv + .env | Standard secrets management |
| CLI | argparse | Simple investigator CLI, no framework overhead |
| HTTP | httpx (async) | External API calls to Etherscan, Arkham, Dune |
| Dune | dune-client SDK | Official Dune Python SDK |
| AI/Content | anthropic SDK (claude-sonnet-4-20250514) | Tweet draft generation |
| Scheduling | schedule library (MVP) | Simple cron-like job runner |
| Logging | Python logging to file + stdout | Full audit trail |

---

## Project Structure

```
onchain_intel/
├── .env                          # Secrets (never commit)
├── .env.example                  # Template for secrets
├── requirements.txt
├── README.md
│
├── db/
│   ├── schema.sql                # Full PostgreSQL schema
│   ├── migrations/               # Future schema changes
│   │   └── 001_initial.sql
│   └── seeds/
│       └── known_exchanges.sql   # Seed data for major CEX wallets
│
├── core/
│   ├── __init__.py
│   ├── config.py                 # Loads .env, validates all required vars
│   ├── database.py               # Connection pool, query helpers
│   └── models.py                 # Python dataclasses matching DB tables
│
├── entity_manager.py             # CLI: manage entities and addresses
├── flow_classifier.py            # Detect flow patterns from transactions
├── signal_engine.py              # Score signals, decide tweet-worthiness  
├── tweet_generator.py            # Claude API: generate tweet drafts
├── enrichment.py                 # Enrich unknown addresses from external APIs
├── dune_connector.py             # Run Dune queries, ingest results
├── draft_queue.py                # CLI: review and manage tweet drafts
│
├── prompts/
│   ├── pattern_a_cex_withdrawal_hold.txt
│   ├── pattern_b_cex_to_cex.txt
│   ├── pattern_c_cex_dex_hold.txt
│   ├── pattern_d_cex_dex_cex.txt
│   ├── pattern_e_cex_defi.txt
│   ├── pattern_f_accumulation.txt
│   └── pattern_g_dormant_activation.txt
│
└── tests/
    ├── test_flow_classifier.py
    ├── test_signal_engine.py
    └── test_tweet_generator.py
```

---

## Database Schema

Run this exactly. Do not modify table names or column names — other code references them directly.

```sql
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
    address             VARCHAR(42)  PRIMARY KEY,     -- lowercase hex
    entity_id           INTEGER      REFERENCES entities(id) ON DELETE SET NULL,
    chain               VARCHAR(20)  DEFAULT 'ethereum',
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
    updated_at          TIMESTAMPTZ  DEFAULT NOW()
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
    FOREIGN KEY (address) REFERENCES addresses(address) ON DELETE CASCADE
);

CREATE INDEX idx_labels_address ON address_labels(address);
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
    updated_at          TIMESTAMPTZ  DEFAULT NOW()
);

CREATE INDEX idx_signals_status    ON signal_events(tweet_status);
CREATE INDEX idx_signals_pattern   ON signal_events(pattern_type);
CREATE INDEX idx_signals_score     ON signal_events(score DESC);
CREATE INDEX idx_signals_block     ON signal_events(block_time DESC);
CREATE INDEX idx_signals_entity_from ON signal_events(from_entity_id);
CREATE INDEX idx_signals_entity_to   ON signal_events(to_entity_id);

-- ─────────────────────────────────────────────
-- ENTITY ACTIVITY LOG  
-- Permanent record of all entity actions
-- Enables: "entity has been accumulating since X" statements
-- ─────────────────────────────────────────────
CREATE TABLE entity_activity_log (
    id                  SERIAL       PRIMARY KEY,
    entity_id           INTEGER      NOT NULL REFERENCES entities(id),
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
    created_at          TIMESTAMPTZ  DEFAULT NOW()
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
    address             VARCHAR(42)  PRIMARY KEY,
    name                VARCHAR(100) NOT NULL,        -- "Uniswap V3 Router", "Sushiswap Router"
    protocol            VARCHAR(50)  NOT NULL,        -- "uniswap", "sushiswap", "curve" etc
    version             VARCHAR(20),
    chain               VARCHAR(20)  DEFAULT 'ethereum',
    is_active           BOOLEAN      DEFAULT TRUE,
    created_at          TIMESTAMPTZ  DEFAULT NOW()
);

-- ─────────────────────────────────────────────
-- KNOWN CEX WALLETS  
-- Reference table for CEX detection (supplements Dune labels)
-- ─────────────────────────────────────────────
CREATE TABLE cex_wallets (
    address             VARCHAR(42)  PRIMARY KEY,
    exchange_name       VARCHAR(100) NOT NULL,        -- "Binance", "Coinbase" etc
    wallet_label        VARCHAR(255),                 -- "Binance Hot Wallet 1"
    wallet_type         VARCHAR(50)  DEFAULT 'hot_wallet',
    -- VALUES: hot_wallet, cold_wallet, deposit_wallet, fee_wallet
    source              VARCHAR(50)  DEFAULT 'dune',
    confidence          NUMERIC(3,2) DEFAULT 0.90,
    chain               VARCHAR(20)  DEFAULT 'ethereum',
    is_active           BOOLEAN      DEFAULT TRUE,
    created_at          TIMESTAMPTZ  DEFAULT NOW()
);

CREATE INDEX idx_cex_exchange ON cex_wallets(exchange_name);

-- ─────────────────────────────────────────────
-- ENRICHMENT JOBS
-- Queue and status tracking for address enrichment
-- ─────────────────────────────────────────────
CREATE TABLE enrichment_jobs (
    id                  SERIAL       PRIMARY KEY,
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
```

---

## Seed Data

```sql
-- db/seeds/known_exchanges.sql
-- Seed CEX wallets (add more from Dune labels.addresses)

INSERT INTO entities (name, entity_type, is_confirmed, confidence) VALUES
('Binance',   'exchange', TRUE, 0.99),
('Coinbase',  'exchange', TRUE, 0.99),
('OKX',       'exchange', TRUE, 0.99),
('Bybit',     'exchange', TRUE, 0.99),
('Kraken',    'exchange', TRUE, 0.99),
('Bitfinex',  'exchange', TRUE, 0.99),
('KuCoin',    'exchange', TRUE, 0.99),
('Gemini',    'exchange', TRUE, 0.99)
ON CONFLICT DO NOTHING;

-- Seed known DEX contracts (Ethereum mainnet)
INSERT INTO dex_contracts (address, name, protocol, version) VALUES
('0x7a250d5630b4cf539739df2c5dacb4c659f2488d', 'Uniswap V2 Router',      'uniswap',    'v2'),
('0xe592427a0aece92de3edee1f18e0157c05861564', 'Uniswap V3 Router',      'uniswap',    'v3'),
('0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45', 'Uniswap Universal Router','uniswap',   'universal'),
('0xd9e1ce17f2641f24ae83637ab66a2cca9c378b9f', 'SushiSwap Router',       'sushiswap',  'v1'),
('0x1111111254eeb25477b68fb85ed929f73a960582', '1inch V5 Aggregator',    '1inch',      'v5'),
('0x111111125421ca6dc452d289314280a0f8842a65', '1inch V6 Aggregator',    '1inch',      'v6'),
('0xdef1c0ded9bec7f1a1670819833240f027b25eff', '0x Exchange Proxy',       '0x',         'v4'),
('0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad', 'Uniswap Universal Router 2', 'uniswap', 'universal2'),
('0x6131b5fae19ea4f9d964eac0408e4408b66337b5', 'KyberSwap',              'kyber',      'v3'),
('0xe66b31678d6c16e9ebf358268a790b763c133750', 'Paraswap',               'paraswap',   'v5')
ON CONFLICT DO NOTHING;
```

---

## Environment Variables

```bash
# .env.example — copy to .env and fill in

# Database
DB_HOST=localhost
DB_PORT=5432
DB_NAME=onchain_intel
DB_USER=postgres
DB_PASSWORD=your_password_here

# Dune Analytics
DUNE_API_KEY=your_dune_api_key
DUNE_QUERY_ID_CEX_WITHDRAWALS=your_main_query_id  # The existing CEX withdrawal query

# Etherscan
ETHERSCAN_API_KEY=your_etherscan_api_key

# Arkham (if available)
ARKHAM_API_KEY=your_arkham_api_key

# Anthropic (for tweet generation)
ANTHROPIC_API_KEY=your_anthropic_api_key

# Optional: for scheduling
POLL_INTERVAL_MINUTES=30
MIN_USD_THRESHOLD=500000
LOOKBACK_HOURS=24

# Logging
LOG_LEVEL=INFO
LOG_FILE=logs/onchain_intel.log
```

---

## Module Specifications

### `core/config.py`

Load and validate all environment variables on startup. Raise a clear error if required vars are missing. Export a single `Config` dataclass that all modules import.

```python
# Expected interface
from core.config import config

config.db_host        # str
config.dune_api_key   # str
config.anthropic_key  # str
config.min_usd        # float (from MIN_USD_THRESHOLD)
```

### `core/database.py`

Connection pool using psycopg2. Provide:
- `get_connection()` — context manager returning a connection
- `execute(sql, params)` — execute with params, return rowcount
- `fetch_one(sql, params)` — return single dict or None
- `fetch_all(sql, params)` — return list of dicts
- `fetch_df(sql, params)` — return pandas DataFrame

All queries use parameterized inputs. Never f-string SQL. Log slow queries (>2s) as warnings.

### `core/models.py`

Python dataclasses for each table. These are data containers only — no ORM, no methods that touch the database.

```python
@dataclass
class Entity:
    id: Optional[int]
    name: str
    entity_type: str
    description: Optional[str]
    is_confirmed: bool
    confidence: float
    twitter_handle: Optional[str]
    notes: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

@dataclass  
class Address:
    address: str          # always lowercase
    entity_id: Optional[int]
    chain: str
    best_label: Optional[str]
    best_label_source: Optional[str]
    address_type: str
    confidence: float
    is_cex_wallet: bool
    is_dex_contract: bool
    needs_review: bool
    enriched_at: Optional[datetime]
    notes: Optional[str]

@dataclass
class SignalEvent:
    id: Optional[int]
    pattern_type: str
    severity: str
    score: int
    tx_hash: Optional[str]
    block_time: Optional[datetime]
    from_address: Optional[str]
    to_address: Optional[str]
    token_symbol: Optional[str]
    amount: Optional[float]
    amount_usd: Optional[float]
    from_entity_id: Optional[int]
    to_entity_id: Optional[int]
    from_entity_name: Optional[str]
    to_entity_name: Optional[str]
    context_json: Optional[dict]
    tweet_draft: Optional[str]
    tweet_status: str

@dataclass
class FlowEvent:
    """Output of flow_classifier.py — input to signal_engine.py"""
    pattern_type: str          # 'cex_withdrawal_hold', 'cex_dex_hold', etc
    transactions: List[dict]   # ordered list of txs in the pattern
    from_address: str
    to_address: str
    from_label: Optional[str]
    to_label: Optional[str]
    token_symbol: str
    total_amount: float
    total_amount_usd: float
    dex_involved: Optional[str]          # 'uniswap', 'sushiswap', etc
    defi_protocol_involved: Optional[str] # 'aave', 'compound', etc
    block_time: datetime
    tx_hash: str
    metadata: dict                        # pattern-specific extra data
```

---

### `flow_classifier.py`

**Purpose:** Takes raw transaction data (from Dune output or direct ingestion) and classifies it into one of seven flow patterns.

**Input:** A list of transaction dicts (from Dune CSV export or dune-client SDK)

**Output:** A list of `FlowEvent` objects

**Patterns to detect:**

```python
FLOW_PATTERNS = {
    'cex_withdrawal_hold':    'CEX → Address (no outbound within 4 hours)',
    'cex_to_cex':             'CEX → Address → Different CEX',
    'cex_dex_hold':           'CEX → Address → DEX Swap → Address',
    'cex_dex_cex':            'CEX → Address → DEX → Address → CEX',
    'cex_defi':               'CEX → Address → DeFi Protocol (Aave, Compound, etc)',
    'accumulation_series':    'Same address received from CEX 3+ times in 7 days',
    'dormant_activation':     'Address inactive >30 days, now receiving/sending',
}
```

**Detection logic:**

```python
class FlowClassifier:
    
    def __init__(self, db_connection, cex_wallets: Set[str], dex_contracts: Set[str]):
        # Load known CEX wallets and DEX contracts from DB on init
        pass
    
    def classify(self, transactions: List[dict]) -> List[FlowEvent]:
        """
        Main entry point. Takes a flat list of transactions,
        groups by recipient address, detects patterns.
        Returns list of FlowEvents sorted by amount_usd DESC.
        """
        pass
    
    def _is_cex_withdrawal(self, tx: dict) -> bool:
        """True if tx.from is in cex_wallets set"""
        pass
    
    def _is_cex_deposit(self, tx: dict) -> bool:
        """True if tx.to is in cex_wallets set"""
        pass
    
    def _is_dex_interaction(self, tx: dict) -> bool:
        """True if tx.to is in dex_contracts set"""
        pass
    
    def _check_accumulation_series(self, address: str, 
                                    transactions: List[dict]) -> bool:
        """
        Check DB: has this address received from any CEX 
        3+ times in the past 7 days?
        """
        pass
    
    def _check_dormant_activation(self, address: str) -> bool:
        """
        Check DB: was last_active_at more than 30 days ago?
        If address not in DB, query Etherscan for last tx date.
        """
        pass
    
    def _load_cex_wallets(self) -> Set[str]:
        """Load all addresses from cex_wallets table"""
        pass
    
    def _load_dex_contracts(self) -> Set[str]:
        """Load all addresses from dex_contracts table"""
        pass
```

---

### `entity_manager.py`

**Purpose:** CLI and programmatic interface for all entity/address CRUD operations.

**CLI commands:**

```bash
# Entity operations
python entity_manager.py entity add --name "Jump Trading" --type market_maker --confirmed --confidence 0.95
python entity_manager.py entity get --name "Jump"          # fuzzy search
python entity_manager.py entity list --type institution
python entity_manager.py entity update --id 5 --notes "Confirmed via Arkham entity page"
python entity_manager.py entity merge --from-id 12 --into-id 5  # merge duplicate entities

# Address operations  
python entity_manager.py address add --address 0x1234... --entity-id 5 --label "Jump Hot Wallet" --source investigator --confidence 0.95
python entity_manager.py address get --address 0x1234...
python entity_manager.py address assign --address 0x1234... --entity-id 5
python entity_manager.py address review                     # show all needs_review=TRUE addresses
python entity_manager.py address resolve --address 0x1234... --entity-id 5 --confirmed

# Position operations
python entity_manager.py position show --entity-id 5
python entity_manager.py position show --name "Jump Trading"
python entity_manager.py position pnl --entity-id 5 --token ETH  # calculate current P&L

# Review queue
python entity_manager.py queue show              # all pending review addresses
python entity_manager.py queue show --limit 20
```

**Programmatic interface (for use by other modules):**

```python
class EntityManager:
    
    def get_entity_by_address(self, address: str) -> Optional[Entity]:
        """Core lookup used by signal engine and tweet generator"""
        pass
    
    def get_or_create_address(self, address: str, 
                               source: str = 'dune') -> Address:
        """
        If address exists: return it.
        If new: insert with needs_review=True, queue enrichment job.
        """
        pass
    
    def update_entity_position(self, entity_id: int, token_symbol: str,
                                amount: float, amount_usd: float,
                                action: str, price_usd: float):
        """
        Update entity_positions table.
        Recalculate avg_buy_price on each receive.
        action: 'receive' or 'send'
        """
        pass
    
    def log_entity_activity(self, entity_id: int, action_type: str,
                             token_symbol: str, amount: float,
                             amount_usd: float, counterparty_label: str,
                             tx_hash: str, block_time: datetime):
        """Write to entity_activity_log"""
        pass
    
    def get_entity_history(self, entity_id: int, 
                            token: Optional[str] = None,
                            days: int = 30) -> List[dict]:
        """Get activity log for an entity. Used for context assembly."""
        pass
    
    def get_entity_position_with_pnl(self, entity_id: int,
                                      token_symbol: str,
                                      current_price: float) -> dict:
        """
        Returns dict with:
        - net_holdings, avg_cost, current_value, unrealized_pnl, unrealized_pnl_pct
        - total_spent_usd, first_buy_date, last_activity_date
        """
        pass
    
    def search_entities(self, query: str) -> List[Entity]:
        """Fuzzy search entity names using pg_trgm"""
        pass
```

---

### `signal_engine.py`

**Purpose:** Score `FlowEvent` objects and decide which are tweet-worthy. Assemble the context JSON that gets passed to the tweet generator.

**Scoring weights (make these configurable — load from DB or config file):**

```python
SCORE_WEIGHTS = {
    # Entity factors
    'known_entity_confirmed':   45,   # is_confirmed=True in our DB
    'known_entity_inferred':    25,   # entity_id set but not confirmed
    'both_entities_known':      10,   # bonus when we know both sides
    
    # Behavioral factors
    'dormant_activation':       35,   # wallet inactive >30 days
    'accumulation_series_3':    20,   # 3rd CEX withdrawal in 7 days
    'accumulation_series_5':    35,   # 5th+ CEX withdrawal in 7 days
    'dex_then_cex':             20,   # traded then deposited = exit signal
    'multi_hop_pattern':        15,   # complex routing = intentional
    'defi_deployment':          15,   # strategic, not just holding
    
    # Size factors
    'usd_500k_1m':              10,
    'usd_1m_5m':                20,
    'usd_5m_20m':               30,
    'usd_over_20m':             45,
    
    # Penalty factors
    'unknown_entity':          -20,   # weaker tweet without name
    'routine_cex_to_cex':      -25,   # likely operational
    'deposit_wallet_receiver': -30,   # going to an exchange deposit wallet
    'low_confidence_label':    -10,   # label confidence < 0.6
}

PUBLISH_THRESHOLD = 40   # minimum score to generate a draft
HIGH_PRIORITY_THRESHOLD = 65  # auto-flag for immediate review
```

**Context assembly** — build this dict before calling tweet generator:

```python
def assemble_context(self, flow_event: FlowEvent, 
                     from_entity: Optional[Entity],
                     to_entity: Optional[Entity],
                     position_data: Optional[dict],
                     history: Optional[List[dict]]) -> dict:
    """
    Build the full context object that gets stored in signal_events.context_json
    and passed to tweet_generator.py.
    
    Must include:
    - pattern_type
    - from_entity_name (or short address if unknown)
    - to_entity_name (or short address if unknown)
    - token_symbol, amount, amount_usd
    - formatted_amount (e.g. "32,919 $ETH")
    - formatted_usd (e.g. "$58M" or "$58.3M" depending on size)
    - block_time_human (e.g. "2 hours ago", "yesterday")
    - exchange_name (if from CEX)
    - dex_name (if DEX involved)
    - defi_protocol (if DeFi involved)
    
    # Position/P&L context (if available)
    - unrealized_pnl_usd
    - unrealized_pnl_pct  
    - unrealized_pnl_human (e.g. "sitting on a loss of $2.8M")
    - avg_cost_usd
    - total_spent_usd_human
    - days_since_first_buy
    - days_dormant (for dormant_activation)
    
    # Series context (for accumulation_series)
    - series_count (how many times in window)
    - series_total_amount
    - series_total_usd
    - series_window_days
    
    # Links
    - etherscan_tx_url
    - arkham_address_url (if entity has arkham_entity_id)
    - short_from_address (first 6 chars, e.g. "0x466a")
    - short_to_address
    """
    pass
```

---

### `tweet_generator.py`

**Purpose:** Takes a scored `SignalEvent` with assembled context and generates a tweet draft using the Claude API.

**Key requirements:**
- Use `claude-sonnet-4-20250514` model
- Each pattern type uses its own prompt template (loaded from `prompts/` directory)
- System prompt enforces Lookonchain tone: neutral, data-first, no hype, no emojis, precise numbers
- Output must pass a validation check before being saved (length, cashtag format, no hallucinated numbers)
- Store both the draft and the raw Claude response in the DB

```python
class TweetGenerator:
    
    def __init__(self):
        self.client = anthropic.Anthropic(api_key=config.anthropic_key)
        self.prompts = self._load_prompts()  # dict of pattern_type -> prompt template
    
    SYSTEM_PROMPT = """
    You are an onchain intelligence analyst generating tweet alerts in the style of @lookonchain.
    
    Rules:
    - Write in third person, neutral tone. No hype, no exclamation marks, no emojis.
    - Always use cashtag format: $ETH, $BTC, $USDT, $USDC
    - Use hashtag format for protocols: #Aave, #Coinbase, #Binance
    - Format large USD amounts: under $1M = "$850K", $1M-$999M = "$2.3M", billions = "$1.2B"
    - Format token amounts with commas: "32,919 $ETH"
    - For unknown addresses use short form: "0x466a" (first 6 chars)
    - For known entities use their full name: "Jump Trading", "BlackRock"
    - Max 280 characters. If context requires more, write 2 tweets as a thread (label as 1/2 and 2/2).
    - End with an Arkham or Etherscan link if provided in context.
    - NEVER invent numbers. Only use data provided in the context object.
    - If P&L data is available, include it — it makes tweets more engaging.
    - If this is a dormant wallet, mention the inactivity period.
    - If this is part of an accumulation series, give cumulative figures.
    
    Output ONLY the tweet text. No preamble, no explanation.
    If generating a thread, output each tweet on a new line prefixed with "1/2:" and "2/2:"
    """
    
    def generate(self, signal_event: SignalEvent) -> str:
        """
        Generate tweet draft for a signal event.
        Returns tweet text string.
        Saves draft to signal_events table.
        """
        pass
    
    def _build_user_prompt(self, pattern_type: str, context: dict) -> str:
        """
        Load template from prompts/pattern_X.txt
        Fill in all context variables using str.format_map()
        """
        pass
    
    def _validate_draft(self, draft: str, context: dict) -> Tuple[bool, str]:
        """
        Validate the generated draft:
        - Length check (≤280 per tweet)
        - Verify key numbers appear (amount, entity name if known)
        - No obvious hallucinations (numbers not in context)
        Returns (is_valid, reason_if_invalid)
        """
        pass
    
    def _load_prompts(self) -> dict:
        """Load all .txt files from prompts/ directory"""
        pass
```

**Prompt template example — `prompts/pattern_a_cex_withdrawal_hold.txt`:**

```
Pattern: Large CEX Withdrawal — Holding

Context data:
- Entity: {from_entity_name} withdrew from {exchange_name}
- Amount: {formatted_amount} ({formatted_usd})  
- Token: {token_symbol}
- Time: {block_time_human}
- Receiver: {to_entity_name}
- Receiver known: {to_entity_known}
{pnl_section}
{accumulation_context}

Write a tweet reporting this withdrawal. 
If the receiver is a known entity, name them.
If P&L data is available, include the unrealized gain/loss.
If this continues an accumulation series, mention the cumulative total.
Link: {etherscan_tx_url}
```

---

### `dune_connector.py`

**Purpose:** Run the existing Dune CEX withdrawal query, fetch results, feed them into the flow classifier and entity manager.

```python
class DuneConnector:
    
    def __init__(self):
        self.client = DuneClient(api_key=config.dune_api_key)
        self.query_id = config.dune_query_id_cex_withdrawals
    
    def fetch_latest(self, hours: int = 24, 
                     min_usd: float = 500_000) -> pd.DataFrame:
        """
        Execute the CEX withdrawal query with parameters.
        Returns DataFrame with columns:
        block_time, exchange_wallet, receiver, receiver_name, 
        symbol, amount, amount_usd, tx_hash
        """
        pass
    
    def ingest_results(self, df: pd.DataFrame) -> Dict[str, int]:
        """
        Process Dune results through the full pipeline:
        1. For each row: get_or_create both from and to addresses
        2. Run flow classifier on the batch
        3. Pass FlowEvents to signal engine
        4. Save scored signals to DB
        5. Queue unknown addresses for enrichment
        
        Returns: {'new_addresses': N, 'signals_created': N, 'enrichment_queued': N}
        """
        pass
    
    def run_pipeline(self, hours: int = 24, 
                     min_usd: float = 500_000) -> Dict[str, int]:
        """fetch_latest() → ingest_results() — single entry point for scheduler"""
        pass
```

---

### `enrichment.py`

**Purpose:** Enrich unknown addresses using Etherscan and Arkham APIs. Updates `addresses` and `address_labels` tables.

**Sources and confidence defaults:**

```python
SOURCE_CONFIDENCE = {
    'etherscan_tag':    0.90,   # Etherscan public name tag = high quality
    'arkham_entity':    0.85,   # Arkham entity mapping
    'dune_label':       0.65,   # Dune community labels = moderate
    'investigator':     0.95,   # Manual confirmation = highest
    'inferred':         0.40,   # Behavioral inference = low
}
```

```python
class Enricher:
    
    def enrich_address(self, address: str) -> dict:
        """
        Run all enrichment stages for one address.
        Updates DB. Returns summary of findings.
        
        Stages:
        1. Etherscan name tag lookup
        2. Arkham entity lookup (if API key available)
        3. Dune label expansion query
        4. CEX/DEX contract check (is this a known contract?)
        
        IMPORTANT: This does NOT call wallet_investigator.py.
        That is triggered separately by the investigator for
        high-value unknown addresses.
        """
        pass
    
    def process_queue(self, batch_size: int = 20):
        """
        Pull `batch_size` addresses from enrichment_jobs where status='queued'
        ordered by priority ASC, queued_at ASC.
        Enrich each. Update job status.
        """
        pass
    
    def _etherscan_lookup(self, address: str) -> Optional[dict]:
        """
        GET https://api.etherscan.io/api?module=account&action=txlist
        Parse account name from response.
        Return {label, category, confidence, source_url} or None
        """
        pass
    
    def _arkham_lookup(self, address: str) -> Optional[dict]:
        """
        Query Arkham Intelligence API for entity data.
        Return {entity_name, entity_type, confidence, arkham_entity_id} or None
        """
        pass
    
    def _dune_label_lookup(self, address: str) -> List[dict]:
        """
        Query Dune labels.addresses for this address.
        Return list of {label, category, confidence}
        """
        pass
    
    def _resolve_best_label(self, labels: List[dict]) -> dict:
        """
        Given multiple labels from multiple sources,
        return the single best label and source.
        Priority: investigator > etherscan > arkham > dune > inferred
        """
        pass
```

---

### `draft_queue.py`

**Purpose:** Terminal interface for reviewing generated tweet drafts before publishing.

```bash
# Commands
python draft_queue.py show                    # all pending drafts, sorted by score
python draft_queue.py show --status pending
python draft_queue.py show --min-score 60

# Review a specific signal
python draft_queue.py review --id 42          # show signal data + draft side by side

# Actions
python draft_queue.py approve --id 42         # set status=approved
python draft_queue.py reject --id 42 --reason "duplicate signal"
python draft_queue.py edit --id 42            # open draft in $EDITOR for manual edit
python draft_queue.py regenerate --id 42      # re-run tweet_generator for this signal

# Bulk operations
python draft_queue.py approve-all --min-score 75   # auto-approve high confidence

# Stats
python draft_queue.py stats                   # signals today, approval rate, top entities
```

**Display format for `review`:**

```
════════════════════════════════════════════════════════════
SIGNAL #42 | Score: 72 | Pattern: cex_withdrawal_hold | HIGH
════════════════════════════════════════════════════════════
Time:        2026-06-03 14:32:11 UTC (2 hours ago)
From:        Binance (0x28c6c...)
To:          Jump Trading (0xb87e4...)  [confirmed: etherscan+arkham]
Token:       ETH
Amount:      15,000 ETH
USD Value:   $28.5M
TX Hash:     0xabc...  → https://etherscan.io/tx/0xabc...

ENTITY CONTEXT:
Entity:      Jump Trading | market_maker | confirmed | confidence: 0.95
Position:    Holdings: 142,000 ETH | Avg cost: $1,840 | Current P&L: +$87M (+31%)
Last active: 3 days ago

────────────────────────────────────────────────────────────
DRAFT TWEET:
────────────────────────────────────────────────────────────
Jump Trading withdrew 15,000 $ETH ($28.5M) from #Binance.

The market maker now holds ~142,000 $ETH worth ~$269M, with 
an unrealized gain of ~$87M (+31%) based on their average 
cost of $1,840. https://etherscan.io/tx/0xabc...
────────────────────────────────────────────────────────────
[A]pprove  [E]dit  [R]eject  [G]enerate new  [S]kip  [Q]uit
```

---

## Main Entry Points

### `main.py` — Pipeline runner

```python
"""
Usage:
  python main.py run          # single pipeline run (fetch → classify → signal → draft)
  python main.py schedule     # run on interval from config
  python main.py enrich       # process enrichment queue only
  python main.py stats        # print today's summary stats
"""
```

---

## Build Order (Follow This Exactly)

### Step 1 — Foundation
1. Create project structure and all empty `__init__.py` files
2. Write `requirements.txt` (see below)
3. Write `core/config.py` — load and validate all env vars
4. Write `core/database.py` — connection pool and query helpers
5. Write `core/models.py` — all dataclasses
6. Create PostgreSQL database and run `db/schema.sql`
7. Run `db/seeds/known_exchanges.sql`
8. Write a `test_connection.py` that verifies DB is reachable and tables exist

### Step 2 — Entity Management
9. Write `entity_manager.py` — programmatic interface first, CLI second
10. Test: add an entity, add an address, assign address to entity, retrieve
11. Test: `python entity_manager.py entity add --name "Test Entity" --type whale`

### Step 3 — Flow Classifier
12. Write `flow_classifier.py`
13. Write `tests/test_flow_classifier.py` with synthetic transaction data
14. Test each of the 7 patterns with mock data

### Step 4 — Dune Connector
15. Write `dune_connector.py`
16. Test: run against actual Dune query, print results DataFrame
17. Test: `ingest_results()` with sample data — verify addresses created in DB

### Step 5 — Signal Engine
18. Write `signal_engine.py` — scorer and context assembler
19. Test: score each pattern type with sample data, verify score makes sense

### Step 6 — Tweet Generator
20. Write all 7 prompt templates in `prompts/`
21. Write `tweet_generator.py`
22. Test: generate a tweet for each pattern type with sample context
23. Verify output format matches Lookonchain style

### Step 7 — Enrichment
24. Write `enrichment.py` (Etherscan first, Arkham optional)
25. Test: enrich a known address, verify labels stored correctly

### Step 8 — Draft Queue
26. Write `draft_queue.py`
27. Test full flow: run pipeline → view queue → review draft → approve

### Step 9 — Integration
28. Write `main.py`
29. Run full end-to-end test with real Dune data
30. Verify: Dune results → classified → scored → drafted → in review queue

---

## requirements.txt

```
anthropic>=0.40.0
dune-client>=1.7.0
psycopg2-binary>=2.9.9
pandas>=2.1.0
httpx>=0.27.0
python-dotenv>=1.0.0
schedule>=1.2.1
tabulate>=0.9.0          # for terminal table display in draft_queue
click>=8.1.7             # for CLI (alternative to argparse, cleaner)
```

---

## Integration Points With Existing Tools

### How `wallet_investigator.py` plugs in

After enrichment fails to identify a high-value unknown address, the operator can trigger:

```python
# In enrichment.py — call this for high-priority unknowns
def trigger_deep_investigation(self, address: str, signal_id: int):
    """
    Spawns wallet_investigator.py as subprocess.
    Results from investigator are expected to be written back 
    to entity_manager via:
      entity_manager.address add --address X --entity-id Y --source investigator
    """
    subprocess.run([
        'python', 'wallet_investigator.py', 
        '--address', address,
        '--output-db',   # flag that tells it to write results to entity store
        '--signal-id', str(signal_id)
    ])
```

### How `multi_hop_trace.py` plugs in

When flow classifier detects Pattern C (cex_dex_cex) or D (cex_dex_hold), it can optionally trigger:

```python
# In flow_classifier.py — for complex patterns
def _trace_full_path(self, address: str) -> dict:
    """
    For CEX → DEX → CEX patterns, trace the full path.
    Calls multi_hop_trace.py to get complete routing.
    """
    result = subprocess.run([
        'python', 'multi_hop_trace.py',
        '--address', address,
        '--hops', '3',
        '--json'   # flag for machine-readable output
    ], capture_output=True, text=True)
    return json.loads(result.stdout)
```

**The contract:** `wallet_investigator.py` and `multi_hop_trace.py` should accept a `--json` flag for machine-readable output and an `--output-db` flag that writes findings back to the entity store. If they don't have these flags yet, add them as a follow-up task.

---

## Important Implementation Notes

1. **Addresses are always lowercase hex** in the database. Normalize on insert. Never store checksummed addresses — they cause missed lookups.

2. **Never delete records.** Mark as inactive, superseded, or rejected. This is an intelligence system — history matters.

3. **context_json is sacred.** Once a signal_event is created, its context_json must not be mutated. It is the evidence record that backs the tweet. Store the raw transaction data in it alongside the assembled human-readable fields.

4. **Score is an integer 0–100.** Negative weights can bring it below zero — clamp at 0. Over 100 — clamp at 100.

5. **The tweet generator must never invent data.** If a field is None in context, the prompt template must handle it gracefully (omit the sentence, not substitute a guess).

6. **Enrichment is rate-limited.** Etherscan free tier: 5 calls/sec. Add a rate limiter. Use exponential backoff on 429s. Log all API errors with the full response.

7. **The draft queue is the human checkpoint.** No tweet goes to "approved" status without passing through `draft_queue.py`. The system generates candidates, humans approve.

8. **Log everything.** Every pipeline run, every API call, every signal created, every draft generated. Use Python's logging module writing to both stdout and `logs/onchain_intel.log`.

---

## First Test Run Checklist

After completing all 9 build steps, verify this flow works end-to-end:

```bash
# 1. Check DB connection
python test_connection.py

# 2. Seed a known entity manually
python entity_manager.py entity add --name "Test Whale" --type whale --confirmed
python entity_manager.py address add --address 0xabc123... --entity-id 1 --source investigator

# 3. Run Dune pipeline
python main.py run --hours 24 --min-usd 500000

# 4. Check what was found
python entity_manager.py queue show  # unknown addresses needing review
python draft_queue.py show           # signals with drafted tweets

# 5. Review a draft
python draft_queue.py review --id 1

# 6. Approve it
python draft_queue.py approve --id 1
```

If all 6 steps work, the MVP is complete.