# USD / Stablecoin Denomination End-to-End Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire USD/stablecoin denomination end-to-end through the dashboard's
investigate and trace paths so token/stablecoin flow shows dollar figures
(edge labels, node inflow/outflow), with every existing caller (CLI, tests,
dashboard defaults that don't opt in) unchanged.

**Architecture:** `wallet_investigator.PriceOracle` (historical DefiLlama
prices, already exists) gets its own cache file. `multi_hop_tracer.trace()`
gains an opt-in `min_usd` parameter — when unset, output is byte-for-byte
identical to today; when set, ETH edges are filtered/priced in USD and
ERC-20/stablecoin transfers become graph edges for the first time. The
dashboard threads a new `--enrich-usd` CLI flag into `/api/investigate` and
an optional `min_usd` into `/api/trace`. The frontend renders `$` figures
when `usd_value` is present on every aggregated transaction, falling back to
ETH-only display otherwise.

**Tech Stack:** Python 3 (pandas, networkx, Flask), React 18 + D3 v7 (Vite,
no TypeScript), pytest.

## Global Constraints

- Layer 1 (`wallet_investigator.py`, `multi_hop_tracer.py`) is additive-only;
  mark every new line `# NEW: Feature3(USD trace)`.
- Every new parameter needs a backward-compatible default (`None`/`False`).
- Every new external call (price lookups) is wrapped in try/except — failure
  logs a warning and falls back to the pre-existing ETH-only behavior.
- No ORM, no async/await, anywhere.
- Do not touch `DataNormalizer`, `EtherscanClient._paginate()`,
  `PatternDetector`, or `NodeClassifier.classify()`'s halt order.
- `multi_hop_tracer.trace()`'s return dict keys (`seed`, `chain`, `direction`,
  `hops`, `graph`, `summary`, `bridge_events`, `token_flows`,
  `unknown_high_volume`) are never renamed or removed.
- Addresses are always lowercase; prices cache to `_cache/` with the TTLs
  already documented in CLAUDE.md.
- Activate the venv before running anything: `source
  /home/digitalhub/work/venv/bin/activate`.

---

### Task 1: Fix the `_cache/prices.json` collision

Two unrelated `PriceOracle` classes (`wallet_investigator.py`, Layer 1,
historical DefiLlama prices, 24h TTL, JSON shape `{"coinid:date": price}`;
`core/price_oracle.py`, Layer 2, spot CoinGecko prices, 5-min TTL, JSON shape
`{timestamp, prices: {SYM: price}}`) both read/write the exact same file,
silently clobbering each other's cache. Fix: give the Layer 1 oracle its own
filename.

**Files:**
- Modify: `wallet_investigator.py:1469`
- Test: `tests/test_price_oracle_cache.py` (new)

**Interfaces:**
- Produces: `PriceOracle.CACHE_FILE == "prices_historical.json"` (was
  `"prices.json"`) — no other public API changes.

- [ ] **Step 1: Write the failing test**

Create `tests/test_price_oracle_cache.py`:

```python
"""
tests/test_price_oracle_cache.py
Regression test for the _cache/prices.json collision between
wallet_investigator.PriceOracle (historical, 24h TTL) and
core/price_oracle.py's PriceOracle (spot, 5-min TTL). They must never
write to the same filename.
"""
from wallet_investigator import PriceOracle as HistoricalPriceOracle
from core.price_oracle import PriceOracle as SpotPriceOracle


def test_historical_oracle_uses_dedicated_cache_file():
    assert HistoricalPriceOracle.CACHE_FILE == "prices_historical.json"


def test_historical_and_spot_oracle_caches_do_not_collide():
    # SpotPriceOracle.CACHE_FILE is a full relative path ("_cache/prices.json");
    # HistoricalPriceOracle.CACHE_FILE is just the filename joined onto its
    # own _cache_dir. Compare basenames — they must differ.
    import os
    assert os.path.basename(SpotPriceOracle.CACHE_FILE) != HistoricalPriceOracle.CACHE_FILE
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_price_oracle_cache.py -v`
Expected: FAIL — `test_historical_oracle_uses_dedicated_cache_file` fails
because `CACHE_FILE` is still `"prices.json"`.

- [ ] **Step 3: Implement**

In `wallet_investigator.py`, change line 1469:

```python
    CACHE_FILE = "prices.json"  # NEW: Feature3
```
to:
```python
    CACHE_FILE = "prices_historical.json"  # NEW: Feature3(USD trace) — dedicated filename; core/price_oracle.py owns _cache/prices.json
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_price_oracle_cache.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add wallet_investigator.py tests/test_price_oracle_cache.py
git commit -m "fix: give wallet_investigator.PriceOracle its own cache file

Prevents it from clobbering core/price_oracle.py's spot-price cache —
both previously wrote to _cache/prices.json with incompatible shapes."
```

---

### Task 2: `--enrich-usd` CLI flag for `wallet_investigator.py`

**Files:**
- Modify: `wallet_investigator.py:2949-2955` (the `if __name__ == "__main__":` block)
- Test: `tests/test_wallet_investigator_cli.py` (new)

**Interfaces:**
- Produces: `_parse_cli_enrich_usd(argv: list[str]) -> bool` — module-level
  function in `wallet_investigator.py`, importable for testing without
  running the script.

- [ ] **Step 1: Write the failing test**

Create `tests/test_wallet_investigator_cli.py`:

```python
"""
tests/test_wallet_investigator_cli.py
Unit tests for the --enrich-usd CLI flag parsing in wallet_investigator.py.
"""
from wallet_investigator import _parse_cli_enrich_usd


def test_flag_absent_defaults_to_false():
    argv = ["wallet_investigator.py", "0xabc", "ethereum"]
    assert _parse_cli_enrich_usd(argv) is False


def test_flag_present_returns_true():
    argv = ["wallet_investigator.py", "0xabc", "ethereum", "--enrich-usd"]
    assert _parse_cli_enrich_usd(argv) is True


def test_flag_present_with_other_flags():
    argv = ["wallet_investigator.py", "0xabc", "ethereum", "--export-pdf", "--enrich-usd"]
    assert _parse_cli_enrich_usd(argv) is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_wallet_investigator_cli.py -v`
Expected: FAIL — `ImportError: cannot import name '_parse_cli_enrich_usd'`.

- [ ] **Step 3: Implement**

In `wallet_investigator.py`, immediately above `if __name__ == "__main__":`
(line 2949), add:

```python
def _parse_cli_enrich_usd(argv: list) -> bool:  # NEW: Feature3(USD trace)
    """Whether --enrich-usd was passed on the CLI. Extracted from __main__
    so the flag-parsing rule is unit-testable without running the script."""
    return "--enrich-usd" in argv
```

Then change the `__main__` block from:

```python
if __name__ == "__main__":
    TARGET = sys.argv[1] if len(sys.argv) > 1 else "0xc7A253fD3C61CF69d043e6184c107dF4E29475B5"
    CHAIN  = sys.argv[2] if len(sys.argv) > 2 else "ethereum"

    inv    = WalletInvestigator(chain=CHAIN)
    report = inv.investigate(TARGET, export_pdf=True)  # NEW: Feature7
    inv.print_report(report)
```
to:
```python
if __name__ == "__main__":
    TARGET = sys.argv[1] if len(sys.argv) > 1 else "0xc7A253fD3C61CF69d043e6184c107dF4E29475B5"
    CHAIN  = sys.argv[2] if len(sys.argv) > 2 else "ethereum"
    ENRICH_USD = _parse_cli_enrich_usd(sys.argv)  # NEW: Feature3(USD trace)

    inv    = WalletInvestigator(chain=CHAIN)
    report = inv.investigate(TARGET, enrich_usd=ENRICH_USD, export_pdf=True)  # NEW: Feature3(USD trace) Feature7
    inv.print_report(report)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_wallet_investigator_cli.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add wallet_investigator.py tests/test_wallet_investigator_cli.py
git commit -m "feat: add --enrich-usd CLI flag to wallet_investigator.py"
```

---

### Task 3: Pure USD helper functions in `multi_hop_tracer.py`

These are small, dependency-free functions used later to decide whether an
edge survives USD filtering. Building and testing them before touching
`trace()` means the filtering *rule* is proven correct independent of any
BFS/network mocking.

**Files:**
- Modify: `multi_hop_tracer.py` (add near the top, after the imports/module
  docstring, before `class VolumeAwareEtherscanClient` at line 66)
- Test: `tests/test_multi_hop_tracer.py` (new)

**Interfaces:**
- Produces:
  - `_usd_value_or_none(amount: float, price) -> float | None`
  - `_passes_usd_filter(value_eth: float, usd_value, min_eth: float, min_usd) -> bool`
  - `_token_usd_value(symbol, value_norm: float, price, stablecoins: set) -> float | None`
  - `_passes_token_usd_filter(value_norm: float, usd_value, min_token_usd: float, min_usd: float) -> bool`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_multi_hop_tracer.py`:

```python
"""
tests/test_multi_hop_tracer.py
Unit tests for the USD/asset-aware trace filtering added to
multi_hop_tracer.py. The pure helper functions are tested directly (no
Web3/Etherscan mocking needed); MultiHopTracer.__init__ requires a live
RPC connection so it is never instantiated here.
"""
from multi_hop_tracer import (
    _usd_value_or_none,
    _passes_usd_filter,
    _token_usd_value,
    _passes_token_usd_filter,
)

STABLECOINS = {"usdt", "usdc", "dai"}


class TestUsdValueOrNone:
    def test_returns_none_when_price_missing(self):
        assert _usd_value_or_none(1.5, None) is None

    def test_multiplies_amount_by_price(self):
        assert _usd_value_or_none(2.0, 3000.0) == 6000.0


class TestPassesUsdFilter:
    def test_min_usd_none_falls_back_to_eth_rule_pass(self):
        assert _passes_usd_filter(0.01, None, min_eth=0.001, min_usd=None) is True

    def test_min_usd_none_falls_back_to_eth_rule_fail(self):
        assert _passes_usd_filter(0.0001, None, min_eth=0.001, min_usd=None) is False

    def test_usd_value_missing_falls_back_to_eth_rule(self):
        # Price lookup failed (usd_value=None) — must not silently drop a
        # real edge just because the price API is down.
        assert _passes_usd_filter(0.01, None, min_eth=0.001, min_usd=50.0) is True

    def test_usd_value_present_uses_usd_threshold(self):
        assert _passes_usd_filter(0.01, 30.0, min_eth=0.001, min_usd=50.0) is False
        assert _passes_usd_filter(0.01, 60.0, min_eth=0.001, min_usd=50.0) is True


class TestTokenUsdValue:
    def test_stablecoin_is_one_to_one_usd(self):
        assert _token_usd_value("USDT", 250.0, price=None, stablecoins=STABLECOINS) == 250.0

    def test_stablecoin_case_insensitive(self):
        assert _token_usd_value("usdc", 100.0, price=None, stablecoins=STABLECOINS) == 100.0

    def test_non_stablecoin_uses_price_when_available(self):
        assert _token_usd_value("LINK", 10.0, price=15.0, stablecoins=STABLECOINS) == 150.0

    def test_non_stablecoin_no_price_returns_none(self):
        assert _token_usd_value("LINK", 10.0, price=None, stablecoins=STABLECOINS) is None

    def test_non_string_symbol_returns_none(self):
        assert _token_usd_value(None, 10.0, price=15.0, stablecoins=STABLECOINS) is None


class TestPassesTokenUsdFilter:
    def test_usd_value_present_uses_usd_threshold(self):
        assert _passes_token_usd_filter(1000.0, 40.0, min_token_usd=100.0, min_usd=50.0) is False
        assert _passes_token_usd_filter(1000.0, 60.0, min_token_usd=100.0, min_usd=50.0) is True

    def test_usd_value_missing_falls_back_to_min_token_usd(self):
        assert _passes_token_usd_filter(150.0, None, min_token_usd=100.0, min_usd=50.0) is True
        assert _passes_token_usd_filter(50.0, None, min_token_usd=100.0, min_usd=50.0) is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_multi_hop_tracer.py -v`
Expected: FAIL — `ImportError: cannot import name '_usd_value_or_none'`.

- [ ] **Step 3: Implement**

In `multi_hop_tracer.py`, after the module-level `_SCRIPT_DIR = ...` line
(line 59) and before `class VolumeAwareEtherscanClient` (line 66), add:

```python
# ─────────────────────────────────────────────────────────────────
# USD / ASSET-AWARE FILTERING HELPERS — Feature 3 (USD trace)     # NEW: Feature3(USD trace)
# Pure functions so the filtering rules are unit-testable without  # NEW: Feature3(USD trace)
# a live Web3/Etherscan connection.                                # NEW: Feature3(USD trace)
# ─────────────────────────────────────────────────────────────────

def _usd_value_or_none(amount, price):  # NEW: Feature3(USD trace)
    """amount * price, or None if price is unavailable."""  # NEW: Feature3(USD trace)
    if price is None:  # NEW: Feature3(USD trace)
        return None  # NEW: Feature3(USD trace)
    try:  # NEW: Feature3(USD trace)
        return amount * price  # NEW: Feature3(USD trace)
    except (TypeError, ValueError):  # NEW: Feature3(USD trace)
        return None  # NEW: Feature3(USD trace)


def _passes_usd_filter(value_eth, usd_value, min_eth, min_usd):  # NEW: Feature3(USD trace)
    """Whether an ETH-denominated edge survives the min_eth/min_usd rule.
    Falls back to the ETH-only rule whenever USD filtering is off
    (min_usd is None) or the price lookup failed (usd_value is None) —
    a price-API outage must never silently drop a real edge."""  # NEW: Feature3(USD trace)
    if min_usd is None or usd_value is None:  # NEW: Feature3(USD trace)
        return value_eth >= min_eth  # NEW: Feature3(USD trace)
    return usd_value >= min_usd  # NEW: Feature3(USD trace)


def _token_usd_value(symbol, value_norm, price, stablecoins):  # NEW: Feature3(USD trace)
    """USD-equivalent value for an ERC-20 transfer. Stablecoins are 1:1
    USD (same proxy already used for the token_flows summary table);
    other tokens use `price` (per-unit USD) when available. Returns None
    when neither applies."""  # NEW: Feature3(USD trace)
    if not isinstance(symbol, str):  # NEW: Feature3(USD trace)
        return None  # NEW: Feature3(USD trace)
    if symbol.lower() in stablecoins:  # NEW: Feature3(USD trace)
        return value_norm  # NEW: Feature3(USD trace)
    if price is not None:  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return value_norm * price  # NEW: Feature3(USD trace)
        except (TypeError, ValueError):  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)
    return None  # NEW: Feature3(USD trace)


def _passes_token_usd_filter(value_norm, usd_value, min_token_usd, min_usd):  # NEW: Feature3(USD trace)
    """Whether a token-transfer edge survives filtering once USD filtering
    is active. Falls back to the existing min_token_usd heuristic when a
    real USD value couldn't be computed (fail-safe)."""  # NEW: Feature3(USD trace)
    if usd_value is not None:  # NEW: Feature3(USD trace)
        return usd_value >= min_usd  # NEW: Feature3(USD trace)
    return value_norm >= min_token_usd  # NEW: Feature3(USD trace)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_multi_hop_tracer.py -v`
Expected: PASS (13 tests).

- [ ] **Step 5: Commit**

```bash
git add multi_hop_tracer.py tests/test_multi_hop_tracer.py
git commit -m "feat: add pure USD/asset-aware filtering helpers to multi_hop_tracer"
```

---

### Task 4: `filter_eth_edges` / `filter_token_edges` + safe price-oracle access

Builds the DataFrame-level filtering functions on top of Task 3's
predicates, and the fail-safe price-lookup wrapper methods that `trace()`
will call. Still no BFS/network involved — tested with plain DataFrames and
a bare `MultiHopTracer` instance (constructed via `__new__`, bypassing
`__init__`'s Web3 connection requirement).

**Files:**
- Modify: `multi_hop_tracer.py`
  - Imports (`~L43-55`): add `PriceOracle` to the `from wallet_investigator
    import (...)` block
  - After the Task 3 helpers: add `filter_eth_edges` / `filter_token_edges`
  - `MultiHopTracer.__init__` (`~L353-384`): add `self._price_oracle = None`
  - After `__init__`: add `_get_price_oracle` / `_safe_eth_price` /
    `_safe_token_price` methods
- Test: `tests/test_multi_hop_tracer.py` (extend)

**Interfaces:**
- Consumes: `_usd_value_or_none`, `_passes_usd_filter`, `_token_usd_value`,
  `_passes_token_usd_filter` from Task 3.
- Produces:
  - `filter_eth_edges(df: pd.DataFrame, min_eth: float, min_usd, price_fn=None) -> pd.DataFrame`
    (always returns a frame with a `usd_value` column; does not apply
    `isError` or direction filters — callers still do that).
  - `filter_token_edges(df: pd.DataFrame, min_usd: float, min_token_usd: float, stablecoins: set, price_fn=None) -> pd.DataFrame`
  - `MultiHopTracer._safe_eth_price(self, timestamp) -> float | None`
  - `MultiHopTracer._safe_token_price(self, contract_address, timestamp) -> float | None`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_multi_hop_tracer.py`:

```python
import pandas as pd
import pytest
from multi_hop_tracer import (
    filter_eth_edges,
    filter_token_edges,
    MultiHopTracer,
)
import multi_hop_tracer


def _eth_df():
    return pd.DataFrame([
        {"hash": "0x1", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
         "value_eth": 0.01, "from": "0xa", "to": "0xb", "direction": "out"},
        {"hash": "0x2", "timeStamp": pd.Timestamp("2026-01-02", tz="UTC"),
         "value_eth": 0.0001, "from": "0xa", "to": "0xc", "direction": "out"},
    ])


class TestFilterEthEdges:
    def test_min_usd_none_uses_eth_threshold_only(self):
        out = filter_eth_edges(_eth_df(), min_eth=0.001, min_usd=None)
        assert list(out["hash"]) == ["0x1"]
        assert out["usd_value"].isna().all()

    def test_min_usd_set_uses_price_fn(self):
        out = filter_eth_edges(_eth_df(), min_eth=0.001, min_usd=100.0,
                                price_fn=lambda ts: 3000.0)
        # 0.01 * 3000 = 30 USD (fails 100 threshold); 0.0001 * 3000 = 0.3 USD (fails)
        assert list(out["hash"]) == []

    def test_min_usd_set_price_fn_failure_falls_back_to_eth_rule(self):
        def boom(ts):
            raise RuntimeError("price API down")
        out = filter_eth_edges(_eth_df(), min_eth=0.001, min_usd=100.0, price_fn=boom)
        # price lookup fails for every row -> falls back to value_eth >= min_eth
        assert list(out["hash"]) == ["0x1"]

    def test_empty_df_returns_empty_with_usd_column(self):
        out = filter_eth_edges(pd.DataFrame(), min_eth=0.001, min_usd=None)
        assert out.empty
        assert "usd_value" in out.columns


def _token_df():
    return pd.DataFrame([
        {"hash": "0x1", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
         "value_norm": 500.0, "tokenSymbol": "USDT", "contractAddress": "0xt1",
         "from": "0xa", "to": "0xb", "direction": "out"},
        {"hash": "0x2", "timeStamp": pd.Timestamp("2026-01-01", tz="UTC"),
         "value_norm": 10.0, "tokenSymbol": "LINK", "contractAddress": "0xt2",
         "from": "0xa", "to": "0xc", "direction": "out"},
    ])


class TestFilterTokenEdges:
    def test_stablecoin_passes_on_face_value(self):
        out = filter_token_edges(_token_df(), min_usd=100.0, min_token_usd=100.0,
                                  stablecoins={"usdt"}, price_fn=lambda c, ts: None)
        hashes = list(out["hash"])
        assert "0x1" in hashes  # 500 USDT >= 100

    def test_non_stablecoin_uses_price_fn(self):
        out = filter_token_edges(_token_df(), min_usd=100.0, min_token_usd=100.0,
                                  stablecoins={"usdt"}, price_fn=lambda c, ts: 20.0)
        # LINK: 10 * 20 = 200 USD >= 100
        hashes = list(out["hash"])
        assert "0x2" in hashes

    def test_non_stablecoin_no_price_falls_back_to_min_token_usd(self):
        out = filter_token_edges(_token_df(), min_usd=100.0, min_token_usd=5.0,
                                  stablecoins={"usdt"}, price_fn=lambda c, ts: None)
        # LINK price unavailable -> falls back to value_norm(10) >= min_token_usd(5)
        hashes = list(out["hash"])
        assert "0x2" in hashes

    def test_empty_df_returns_empty_with_usd_column(self):
        out = filter_token_edges(pd.DataFrame(), min_usd=100.0, min_token_usd=100.0,
                                  stablecoins=set())
        assert out.empty
        assert "usd_value" in out.columns


class TestSafePriceAccess:
    def _bare_tracer(self):
        return MultiHopTracer.__new__(MultiHopTracer)

    def test_safe_eth_price_returns_none_when_oracle_unavailable(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        def boom(*a, **kw):
            raise RuntimeError("no network")
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", boom)
        assert tracer._safe_eth_price(pd.Timestamp("2026-01-01", tz="UTC")) is None

    def test_safe_eth_price_uses_oracle_when_available(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        class FakeOracle:
            def get_eth_price(self, ts):
                return 3000.0
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", lambda: FakeOracle())
        assert tracer._safe_eth_price(pd.Timestamp("2026-01-01", tz="UTC")) == 3000.0

    def test_safe_token_price_returns_none_without_contract_address(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        class FakeOracle:
            def get_token_price(self, addr, ts):
                return 20.0
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", lambda: FakeOracle())
        assert tracer._safe_token_price("", pd.Timestamp("2026-01-01", tz="UTC")) is None

    def test_safe_token_price_uses_oracle_when_available(self, monkeypatch):
        tracer = self._bare_tracer()
        tracer._price_oracle = None

        class FakeOracle:
            def get_token_price(self, addr, ts):
                return 20.0
        monkeypatch.setattr(multi_hop_tracer, "PriceOracle", lambda: FakeOracle())
        assert tracer._safe_token_price("0xtoken", pd.Timestamp("2026-01-01", tz="UTC")) == 20.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_multi_hop_tracer.py -v`
Expected: FAIL — `ImportError: cannot import name 'filter_eth_edges'`.

- [ ] **Step 3: Implement**

In `multi_hop_tracer.py`, update the import block (`~L43-55`) from:

```python
from wallet_investigator import (
    EtherscanClient,
    DataNormalizer,
    LabelEnricher,
    GraphBuilder,
    BridgeDetector,
    ClusterAnalyzer,    # NEW: Feature4
    SanctionsChecker,   # NEW: Feature2
    KNOWN_LABELS,
    BRIDGE_CONTRACTS,
    CHAIN_CONFIG,
    ETHERSCAN_ALLOWED_CHAINS,  # NEW: Feature5
)
```
to:
```python
from wallet_investigator import (
    EtherscanClient,
    DataNormalizer,
    LabelEnricher,
    GraphBuilder,
    BridgeDetector,
    ClusterAnalyzer,    # NEW: Feature4
    SanctionsChecker,   # NEW: Feature2
    PriceOracle,        # NEW: Feature3(USD trace)
    KNOWN_LABELS,
    BRIDGE_CONTRACTS,
    CHAIN_CONFIG,
    ETHERSCAN_ALLOWED_CHAINS,  # NEW: Feature5
)
```

Directly below the four Task 3 helper functions, add:

```python
def filter_eth_edges(df, min_eth, min_usd=None, price_fn=None):  # NEW: Feature3(USD trace)
    """Given a normalised normal_txs or internal_txs DataFrame, return the
    rows that should become graph edges under the ETH/USD threshold rules.
    Always returns a frame with a `usd_value` column (None when min_usd is
    unset or a price lookup failed). Does not apply the isError or
    direction filters — callers apply those exactly as before. `price_fn`
    receives a single `timeStamp` value and returns a float or None; only
    called when min_usd is set."""  # NEW: Feature3(USD trace)
    if df.empty:  # NEW: Feature3(USD trace)
        out = df.copy()  # NEW: Feature3(USD trace)
        out["usd_value"] = None  # NEW: Feature3(USD trace)
        return out  # NEW: Feature3(USD trace)

    if min_usd is None:  # NEW: Feature3(USD trace)
        sig = df[df["value_eth"] >= min_eth].copy()  # NEW: Feature3(USD trace)
        sig["usd_value"] = None  # NEW: Feature3(USD trace)
        return sig  # NEW: Feature3(USD trace)

    out = df.copy()  # NEW: Feature3(USD trace)

    def _priced(ts):  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return price_fn(ts) if price_fn else None  # NEW: Feature3(USD trace)
        except Exception:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)

    out["usd_value"] = out.apply(  # NEW: Feature3(USD trace)
        lambda r: _usd_value_or_none(r["value_eth"], _priced(r["timeStamp"])), axis=1)  # NEW: Feature3(USD trace)
    mask = out.apply(  # NEW: Feature3(USD trace)
        lambda r: _passes_usd_filter(r["value_eth"], r["usd_value"], min_eth, min_usd),  # NEW: Feature3(USD trace)
        axis=1)  # NEW: Feature3(USD trace)
    return out[mask]  # NEW: Feature3(USD trace)


def filter_token_edges(df, min_usd, min_token_usd, stablecoins, price_fn=None):  # NEW: Feature3(USD trace)
    """Given an already direction-filtered, legitimate (non-spoofed) ERC-20
    transfers DataFrame, return the rows that should become graph edges
    once USD filtering is active. Adds a `usd_value` column (stablecoins
    treated as 1:1 USD; other tokens priced via `price_fn(contractAddress,
    timeStamp)`, falling back to the existing min_token_usd heuristic when
    a real price is unavailable). Callers only invoke this when min_usd is
    not None."""  # NEW: Feature3(USD trace)
    if df.empty:  # NEW: Feature3(USD trace)
        out = df.copy()  # NEW: Feature3(USD trace)
        out["usd_value"] = None  # NEW: Feature3(USD trace)
        return out  # NEW: Feature3(USD trace)

    out = df.copy()  # NEW: Feature3(USD trace)

    def _priced(row):  # NEW: Feature3(USD trace)
        sym = row["tokenSymbol"]  # NEW: Feature3(USD trace)
        if isinstance(sym, str) and sym.lower() in stablecoins:  # NEW: Feature3(USD trace)
            return None  # stablecoin path is handled directly by _token_usd_value  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return price_fn(row.get("contractAddress", ""), row["timeStamp"]) if price_fn else None  # NEW: Feature3(USD trace)
        except Exception:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)

    out["usd_value"] = out.apply(  # NEW: Feature3(USD trace)
        lambda r: _token_usd_value(r["tokenSymbol"], r["value_norm"], _priced(r), stablecoins),  # NEW: Feature3(USD trace)
        axis=1)  # NEW: Feature3(USD trace)
    mask = out.apply(  # NEW: Feature3(USD trace)
        lambda r: _passes_token_usd_filter(r["value_norm"], r["usd_value"], min_token_usd, min_usd),  # NEW: Feature3(USD trace)
        axis=1)  # NEW: Feature3(USD trace)
    return out[mask]  # NEW: Feature3(USD trace)
```

In `MultiHopTracer.__init__`, directly below `self.sanctions_checker =
SanctionsChecker()             # NEW: Feature2` (end of `__init__`, `~L384`),
add:

```python
        self._price_oracle = None                               # NEW: Feature3(USD trace)
```

Directly below `__init__` (before the `MAX_BFS_RECORDS` class attribute or
right after it — either works; place it right after `__init__` ends, before
`MAX_BFS_RECORDS = 30_000`), add three new methods:

```python
    def _get_price_oracle(self):  # NEW: Feature3(USD trace)
        """Lazily construct the historical PriceOracle. Returns None (and
        never retries) if construction fails, so a broken oracle degrades
        USD filtering to the ETH-only fallback instead of crashing the
        trace."""  # NEW: Feature3(USD trace)
        if self._price_oracle is None:  # NEW: Feature3(USD trace)
            try:  # NEW: Feature3(USD trace)
                self._price_oracle = PriceOracle()  # NEW: Feature3(USD trace)
            except Exception as e:  # NEW: Feature3(USD trace)
                print(f"  [!!] PriceOracle unavailable: {e} — USD filtering falls back to ETH-only")  # NEW: Feature3(USD trace)
                self._price_oracle = False  # sentinel: tried and failed  # NEW: Feature3(USD trace)
        return self._price_oracle or None  # NEW: Feature3(USD trace)

    def _safe_eth_price(self, timestamp):  # NEW: Feature3(USD trace)
        """Historical ETH price at `timestamp`, or None on any failure."""  # NEW: Feature3(USD trace)
        oracle = self._get_price_oracle()  # NEW: Feature3(USD trace)
        if oracle is None:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return oracle.get_eth_price(timestamp)  # NEW: Feature3(USD trace)
        except Exception:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)

    def _safe_token_price(self, contract_address, timestamp):  # NEW: Feature3(USD trace)
        """Historical token price at `timestamp`, or None on any failure
        or when contract_address is empty."""  # NEW: Feature3(USD trace)
        oracle = self._get_price_oracle()  # NEW: Feature3(USD trace)
        if oracle is None or not contract_address:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return oracle.get_token_price(contract_address, timestamp)  # NEW: Feature3(USD trace)
        except Exception:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_multi_hop_tracer.py -v`
Expected: PASS (all tests from Task 3 + Task 4, ~23 total).

- [ ] **Step 5: Commit**

```bash
git add multi_hop_tracer.py tests/test_multi_hop_tracer.py
git commit -m "feat: add filter_eth_edges/filter_token_edges and safe price-oracle access"
```

---

### Task 5: Wire `min_usd` into `trace()`'s ETH edge sections

Replace the two ETH-edge filter call sites (normal txs, internal txs) with
`filter_eth_edges`, add the new `min_usd` parameter to `trace()`, and carry
`token`/`usd_value` onto the per-tx records and graph edges. This task has
no new unit tests of its own — the filtering *rule* is already proven in
Task 4; this is the mechanical wiring, verified by re-running the full
suite (regression) and a static import check.

**Files:**
- Modify: `multi_hop_tracer.py:394-403` (signature), `~L523-583` (normal
  edges), `~L584-619` (internal edges)

**Interfaces:**
- Consumes: `filter_eth_edges` (Task 4), `self._safe_eth_price` (Task 4).
- Produces: `trace(..., min_usd: float = None)` — new keyword param.

- [ ] **Step 1: Update the `trace()` signature**

Change (`~L394-403`):

```python
    def trace(
        self,
        seed_address:  str,
        max_depth:     int   = 3,
        min_eth:       float = 0.001,
        max_nodes:     int   = 100,
        direction:     str   = "forward",
        sleep_between: float = 0.3,
        trace_tokens:  bool  = True,
        min_token_usd: float = 100.0,
    ) -> dict:
```
to:
```python
    def trace(
        self,
        seed_address:  str,
        max_depth:     int   = 3,
        min_eth:       float = 0.001,
        max_nodes:     int   = 100,
        direction:     str   = "forward",
        sleep_between: float = 0.3,
        trace_tokens:  bool  = True,
        min_token_usd: float = 100.0,
        min_usd:       float = None,  # NEW: Feature3(USD trace)
    ) -> dict:
```

Also update the print banner directly below (~L411) — after the existing
`print(f"  Min ETH      : ...")` line, add:

```python
        print(f"  Min USD      : {'$' + format(min_usd, ',.2f') if min_usd is not None else 'off (ETH-only)'}")  # NEW: Feature3(USD trace)
```

- [ ] **Step 2: Update the normal-tx edge section**

Change (`~L551-583`, inside `if not df.empty:` after the bridge-detection
block):

```python
                # Add normal tx edges to graph
                # FIX: Filter edges by direction — forward traces show only outflows,
                # backward traces show only inflows. This ensures seed stays central.
                sig = df[(df["value_eth"] >= min_eth) & (df["isError"] == 0)]
                if direction == "forward":
                    sig = sig[sig["direction"] == "out"]
                else:  # backward
                    sig = sig[sig["direction"] == "in"]

                # NEW: EdgeWeightAggregation + MultiTxEdges — sum weights and
                # store each individual transaction for per-tx CSV output
                for _, tx in sig.iterrows():
                    if tx["from"] and tx["to"]:
                        tx_record = {
                            "hash":       tx["hash"],
                            "weight":     tx["value_eth"],
                            "block":      tx["blockNumber"],
                            "block_time": tx.get("timeStamp", ""),
                        }
                        if G.has_edge(tx["from"], tx["to"]):
                            G[tx["from"]][tx["to"]]["weight"] += tx["value_eth"]
                            G[tx["from"]][tx["to"]]["tx_count"] += 1
                            G[tx["from"]][tx["to"]]["transactions"].append(tx_record)
                        else:
                            G.add_edge(
                                tx["from"], tx["to"],
                                weight=tx["value_eth"],
                                tx_hash=tx["hash"],
                                block=tx["blockNumber"],
                                tx_count=1,
                                transactions=[tx_record],
                            )
```
to:
```python
                # Add normal tx edges to graph
                # FIX: Filter edges by direction — forward traces show only outflows,
                # backward traces show only inflows. This ensures seed stays central.
                sig = filter_eth_edges(  # NEW: Feature3(USD trace)
                    df[df["isError"] == 0], min_eth, min_usd, self._safe_eth_price)  # NEW: Feature3(USD trace)
                if direction == "forward":
                    sig = sig[sig["direction"] == "out"]
                else:  # backward
                    sig = sig[sig["direction"] == "in"]

                # NEW: EdgeWeightAggregation + MultiTxEdges — sum weights and
                # store each individual transaction for per-tx CSV output
                for _, tx in sig.iterrows():
                    if tx["from"] and tx["to"]:
                        tx_record = {
                            "hash":       tx["hash"],
                            "weight":     tx["value_eth"],
                            "block":      tx["blockNumber"],
                            "block_time": tx.get("timeStamp", ""),
                            "token":      "ETH",                       # NEW: Feature3(USD trace)
                            "usd_value":  tx.get("usd_value"),         # NEW: Feature3(USD trace)
                        }
                        if G.has_edge(tx["from"], tx["to"]):
                            G[tx["from"]][tx["to"]]["weight"] += tx["value_eth"]
                            G[tx["from"]][tx["to"]]["tx_count"] += 1
                            G[tx["from"]][tx["to"]]["transactions"].append(tx_record)
                        else:
                            G.add_edge(
                                tx["from"], tx["to"],
                                weight=tx["value_eth"],
                                tx_hash=tx["hash"],
                                block=tx["blockNumber"],
                                tx_count=1,
                                transactions=[tx_record],
                                token="ETH",                           # NEW: Feature3(USD trace)
                                usd_value=tx_record["usd_value"],      # NEW: Feature3(USD trace)
                            )
```

- [ ] **Step 3: Update the internal-tx edge section**

Change (`~L584-619`):

```python
            if not internal_df.empty:
                int_sig = internal_df[internal_df["value_eth"] >= min_eth]
                # FIX: Filter by direction to match forward/backward trace semantics
                if direction == "forward":
                    int_sig = int_sig[int_sig["direction"] == "out"]
                else:  # backward
                    int_sig = int_sig[int_sig["direction"] == "in"]

                # NEW: EdgeWeightAggregation + MultiTxEdges — sum weights and
                # store each individual internal tx for per-tx CSV output
                for _, tx in int_sig.iterrows():
                    if tx["from"] and tx["to"]:
                        tx_record = {
                            "hash":       tx.get("hash", ""),
                            "weight":     tx["value_eth"],
                            "block":      0,
                            "block_time": tx.get("timeStamp", ""),
                            "internal":   True,
                        }
                        if G.has_edge(tx["from"], tx["to"]):
                            G[tx["from"]][tx["to"]]["weight"] += tx["value_eth"]
                            G[tx["from"]][tx["to"]]["tx_count"] += 1
                            G[tx["from"]][tx["to"]]["transactions"].append(tx_record)
                        else:
                            G.add_edge(
                                tx["from"], tx["to"],
                                weight=tx["value_eth"],
                                tx_hash=tx.get("hash", ""),
                                block=0,
                                internal=True,
                                tx_count=1,
                                transactions=[tx_record],
                            )
```
to:
```python
            if not internal_df.empty:
                int_sig = filter_eth_edges(  # NEW: Feature3(USD trace)
                    internal_df, min_eth, min_usd, self._safe_eth_price)  # NEW: Feature3(USD trace)
                # FIX: Filter by direction to match forward/backward trace semantics
                if direction == "forward":
                    int_sig = int_sig[int_sig["direction"] == "out"]
                else:  # backward
                    int_sig = int_sig[int_sig["direction"] == "in"]

                # NEW: EdgeWeightAggregation + MultiTxEdges — sum weights and
                # store each individual internal tx for per-tx CSV output
                for _, tx in int_sig.iterrows():
                    if tx["from"] and tx["to"]:
                        tx_record = {
                            "hash":       tx.get("hash", ""),
                            "weight":     tx["value_eth"],
                            "block":      0,
                            "block_time": tx.get("timeStamp", ""),
                            "internal":   True,
                            "token":      "ETH",                       # NEW: Feature3(USD trace)
                            "usd_value":  tx.get("usd_value"),         # NEW: Feature3(USD trace)
                        }
                        if G.has_edge(tx["from"], tx["to"]):
                            G[tx["from"]][tx["to"]]["weight"] += tx["value_eth"]
                            G[tx["from"]][tx["to"]]["tx_count"] += 1
                            G[tx["from"]][tx["to"]]["transactions"].append(tx_record)
                        else:
                            G.add_edge(
                                tx["from"], tx["to"],
                                weight=tx["value_eth"],
                                tx_hash=tx.get("hash", ""),
                                block=0,
                                internal=True,
                                tx_count=1,
                                transactions=[tx_record],
                                token="ETH",                           # NEW: Feature3(USD trace)
                                usd_value=tx_record["usd_value"],      # NEW: Feature3(USD trace)
                            )
```

- [ ] **Step 4: Verify with a syntax/import check and full regression run**

Run: `python -c "import multi_hop_tracer"`
Expected: no output, exit code 0 (proves no syntax errors).

Run: `python -m pytest tests/ -q`
Expected: PASS, same pass count as before this task (no regressions — this
task only rewires already-tested helpers into `trace()`, which nothing in
the suite invokes directly yet).

- [ ] **Step 5: Commit**

```bash
git add multi_hop_tracer.py
git commit -m "feat: wire min_usd into trace()'s ETH edge filtering"
```

---

### Task 6: Add token/stablecoin edges to the graph when `min_usd` is set

**Files:**
- Modify: `multi_hop_tracer.py:~L732-757` (inside the `trace_tokens` block,
  after `erc20_df = legit` and the `stablecoins` set definition)

**Interfaces:**
- Consumes: `filter_token_edges`, `self._safe_token_price` (Task 4),
  `min_usd` (Task 5).

- [ ] **Step 1: Locate the insertion point and add the edge-building block**

Find this existing code (`~L730-757`):

```python
                        # Only process legitimate tokens going forward
                        erc20_df = legit

                        # Record significant token flows for the summary report
                        # "Significant" = value_norm above min_token_usd threshold.
                        # We use a rough USD proxy: USDT/USDC value_norm ≈ USD,
                        # other tokens recorded by volume only (no price oracle).
                        stablecoins = {"usdt", "usdc", "dai", "busd", "tusd",
                                       "usdd", "frax", "gusd", "usdp", "lusd"}
                        sig_erc20 = erc20_df[
                            erc20_df["tokenSymbol"].str.lower().isin(stablecoins) |
                            (erc20_df["value_norm"] >= min_token_usd)
                        ]
```

Immediately after that `sig_erc20 = erc20_df[...]` statement (and before the
`if not sig_erc20.empty:` block that prints the summary), insert:

```python
                        # NEW: Feature3(USD trace) — render legitimate token
                        # transfers as graph edges once USD filtering is
                        # active, so stablecoin/token flow is visible in the
                        # rendered graph (previously used only for BFS
                        # traversal + the token_flows summary table above).
                        if min_usd is not None and not erc20_df.empty:  # NEW: Feature3(USD trace)
                            tok_dir = erc20_df[  # NEW: Feature3(USD trace)
                                erc20_df["direction"] == ("out" if direction == "forward" else "in")]  # NEW: Feature3(USD trace)
                            tok_sig = filter_token_edges(  # NEW: Feature3(USD trace)
                                tok_dir, min_usd, min_token_usd, stablecoins, self._safe_token_price)  # NEW: Feature3(USD trace)
                            for _, tx in tok_sig.iterrows():  # NEW: Feature3(USD trace)
                                if tx["from"] and tx["to"]:  # NEW: Feature3(USD trace)
                                    tok_record = {  # NEW: Feature3(USD trace)
                                        "hash":       tx.get("hash", ""),  # NEW: Feature3(USD trace)
                                        "weight":     tx["value_norm"],  # NEW: Feature3(USD trace)
                                        "block":      0,  # NEW: Feature3(USD trace)
                                        "block_time": tx.get("timeStamp", ""),  # NEW: Feature3(USD trace)
                                        "token":      tx.get("tokenSymbol", "ERC20"),  # NEW: Feature3(USD trace)
                                        "usd_value":  tx.get("usd_value"),  # NEW: Feature3(USD trace)
                                    }  # NEW: Feature3(USD trace)
                                    if G.has_edge(tx["from"], tx["to"]):  # NEW: Feature3(USD trace)
                                        G[tx["from"]][tx["to"]]["weight"] += tx["value_norm"]  # NEW: Feature3(USD trace)
                                        G[tx["from"]][tx["to"]]["tx_count"] += 1  # NEW: Feature3(USD trace)
                                        G[tx["from"]][tx["to"]]["transactions"].append(tok_record)  # NEW: Feature3(USD trace)
                                    else:  # NEW: Feature3(USD trace)
                                        G.add_edge(  # NEW: Feature3(USD trace)
                                            tx["from"], tx["to"],  # NEW: Feature3(USD trace)
                                            weight=tx["value_norm"],  # NEW: Feature3(USD trace)
                                            tx_hash=tx.get("hash", ""),  # NEW: Feature3(USD trace)
                                            block=0,  # NEW: Feature3(USD trace)
                                            tx_count=1,  # NEW: Feature3(USD trace)
                                            transactions=[tok_record],  # NEW: Feature3(USD trace)
                                            token=tx.get("tokenSymbol", "ERC20"),  # NEW: Feature3(USD trace)
                                            usd_value=tok_record["usd_value"],  # NEW: Feature3(USD trace)
                                        )  # NEW: Feature3(USD trace)
```

- [ ] **Step 2: Verify with a syntax/import check and full regression run**

Run: `python -c "import multi_hop_tracer"`
Expected: no output, exit code 0.

Run: `python -m pytest tests/ -q`
Expected: PASS, no regressions.

- [ ] **Step 3: Commit**

```bash
git add multi_hop_tracer.py
git commit -m "feat: render token/stablecoin transfers as graph edges when min_usd is set"
```

---

### Task 7: Thread `min_usd` and `token`/`usd_value` through the CLI and CSV output

**Files:**
- Modify: `multi_hop_tracer.py:1591-1649` (the `if __name__ == "__main__":` block)

**Interfaces:**
- Produces: 6th optional CLI positional arg `min_usd`; two new CSV columns
  (`token`, `usd_value`) in `trace_{short}_{direction}.csv`.

- [ ] **Step 1: Update CLI arg parsing and the `trace()` call**

Change (`~L1591-1609`):

```python
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python multi_hop_tracer.py <address> [forward|backward] [depth] [min_eth] [chain]")
        sys.exit(1)

    target    = sys.argv[1]
    direction = sys.argv[2] if len(sys.argv) > 2 else "forward"
    max_depth = int(sys.argv[3])   if len(sys.argv) > 3 else 3
    min_eth   = float(sys.argv[4]) if len(sys.argv) > 4 else 0.001
    chain     = sys.argv[5]        if len(sys.argv) > 5 else "ethereum"

    tracer = MultiHopTracer(chain=chain)
    result = tracer.trace(
        seed_address=target,
        max_depth=max_depth,
        direction=direction,
        min_eth=min_eth,
        max_nodes=100,
    )
    tracer.print_trace(result)
```
to:
```python
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python multi_hop_tracer.py <address> [forward|backward] [depth] [min_eth] [chain] [min_usd]")
        sys.exit(1)

    target      = sys.argv[1]
    direction   = sys.argv[2] if len(sys.argv) > 2 else "forward"
    max_depth   = int(sys.argv[3])   if len(sys.argv) > 3 else 3
    min_eth     = float(sys.argv[4]) if len(sys.argv) > 4 else 0.001
    chain       = sys.argv[5]        if len(sys.argv) > 5 else "ethereum"
    min_usd_arg = sys.argv[6]        if len(sys.argv) > 6 else ""  # NEW: Feature3(USD trace)
    min_usd     = float(min_usd_arg) if min_usd_arg not in ("", "None") else None  # NEW: Feature3(USD trace)

    tracer = MultiHopTracer(chain=chain)
    result = tracer.trace(
        seed_address=target,
        max_depth=max_depth,
        direction=direction,
        min_eth=min_eth,
        max_nodes=100,
        min_usd=min_usd,  # NEW: Feature3(USD trace)
    )
    tracer.print_trace(result)
```

- [ ] **Step 2: Add `token`/`usd_value` to the CSV edge rows**

Change (`~L1617-1644`):

```python
    edge_rows = []
    for u, v, d in result["graph"].edges(data=True):
        transactions = d.get("transactions", [])
        if transactions:
            total = len(transactions)
            for tx in transactions:
                edge_rows.append({
                    "from":          u,
                    "to":            v,
                    "weight":        tx["weight"],
                    "tx_hash":       tx.get("hash", ""),
                    "block_time":    tx.get("block_time", ""),
                    "internal":      tx.get("internal", False),
                    "tx_count_pair": total,
                })
        else:
            # Fallback for edges without transaction list
            edge_rows.append({
                "from":          u,
                "to":            v,
                "weight":        d.get("weight", 0),
                "tx_hash":       d.get("tx_hash", ""),
                "block_time":    "",
                "internal":      d.get("internal", False),
                "tx_count_pair": 1,
            })
```
to:
```python
    edge_rows = []
    for u, v, d in result["graph"].edges(data=True):
        transactions = d.get("transactions", [])
        if transactions:
            total = len(transactions)
            for tx in transactions:
                edge_rows.append({
                    "from":          u,
                    "to":            v,
                    "weight":        tx["weight"],
                    "tx_hash":       tx.get("hash", ""),
                    "block_time":    tx.get("block_time", ""),
                    "internal":      tx.get("internal", False),
                    "tx_count_pair": total,
                    "token":         tx.get("token", "ETH"),        # NEW: Feature3(USD trace)
                    "usd_value":     tx.get("usd_value"),           # NEW: Feature3(USD trace)
                })
        else:
            # Fallback for edges without transaction list
            edge_rows.append({
                "from":          u,
                "to":            v,
                "weight":        d.get("weight", 0),
                "tx_hash":       d.get("tx_hash", ""),
                "block_time":    "",
                "internal":      d.get("internal", False),
                "tx_count_pair": 1,
                "token":         d.get("token", "ETH"),             # NEW: Feature3(USD trace)
                "usd_value":     d.get("usd_value"),                # NEW: Feature3(USD trace)
            })
```

- [ ] **Step 3: Verify with a syntax/import check and full regression run**

Run: `python -c "import multi_hop_tracer"`
Expected: no output, exit code 0.

Run: `python -m pytest tests/ -q`
Expected: PASS, no regressions.

- [ ] **Step 4: Commit**

```bash
git add multi_hop_tracer.py
git commit -m "feat: thread min_usd CLI arg and token/usd_value CSV columns through multi_hop_tracer"
```

---

### Task 8: `/api/investigate` sends `--enrich-usd`

**Files:**
- Modify: `dashboard/app.py:460-472`
- Test: `tests/test_api_endpoints.py` (extend)

**Interfaces:**
- Consumes: `--enrich-usd` flag (Task 2).
- Produces: request body key `enrich_usd` (bool, default `True`).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_api_endpoints.py` (near the other investigate/trace tests,
e.g. after `TestMissingRoutes` or wherever `test_investigate_without_address_400_json`
lives):

```python
class TestInvestigateEnrichUsd:
    """/api/investigate — --enrich-usd threading (Deliverable 1)."""

    def _capture_cmd(self, monkeypatch):
        captured = {}
        def fake_spawn_job(cmd, meta):
            captured["cmd"] = cmd
            captured["meta"] = meta
            return "job-123"
        monkeypatch.setattr(app_module, "spawn_job", fake_spawn_job)
        return captured

    def test_enrich_usd_flag_included_by_default(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/investigate",
                            json={"address": "0x1234567890123456789012345678901234567890"})
        assert resp.status_code == 200
        assert "--enrich-usd" in captured["cmd"]

    def test_enrich_usd_flag_omitted_when_explicitly_disabled(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/investigate",
                            json={"address": "0x1234567890123456789012345678901234567890",
                                  "enrich_usd": False})
        assert resp.status_code == 200
        assert "--enrich-usd" not in captured["cmd"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_api_endpoints.py -v -k TestInvestigateEnrichUsd`
Expected: FAIL — `test_enrich_usd_flag_included_by_default` fails because
`--enrich-usd` is not in the command.

- [ ] **Step 3: Implement**

In `dashboard/app.py`, change (`~L460-472`):

```python
@app.post("/api/investigate")
def api_investigate():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    chain = (data.get("chain") or "ethereum").strip()
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [sys.executable, str(PROJECT_DIR / "wallet_investigator.py"), address, chain]
    job_id = spawn_job(cmd, {"type": "investigate", "address": address, "chain": chain})
    return jsonify({"job_id": job_id})
```
to:
```python
@app.post("/api/investigate")
def api_investigate():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    chain = (data.get("chain") or "ethereum").strip()
    enrich_usd = data.get("enrich_usd", True)  # NEW: Feature3(USD trace) — on by default
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [sys.executable, str(PROJECT_DIR / "wallet_investigator.py"), address, chain]
    if enrich_usd:  # NEW: Feature3(USD trace)
        cmd.append("--enrich-usd")  # NEW: Feature3(USD trace)
    job_id = spawn_job(cmd, {"type": "investigate", "address": address, "chain": chain,
                             "enrich_usd": bool(enrich_usd)})  # NEW: Feature3(USD trace)
    return jsonify({"job_id": job_id})
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_api_endpoints.py -v -k TestInvestigateEnrichUsd`
Expected: PASS (2 tests).

- [ ] **Step 5: Run the full API test file to confirm no regressions**

Run: `python -m pytest tests/test_api_endpoints.py -q`
Expected: PASS, same pass count as before plus 2 new tests.

- [ ] **Step 6: Commit**

```bash
git add dashboard/app.py tests/test_api_endpoints.py
git commit -m "feat: /api/investigate sends --enrich-usd by default"
```

---

### Task 9: `/api/trace` threads `min_usd`

**Files:**
- Modify: `dashboard/app.py:493-515`
- Test: `tests/test_api_endpoints.py` (extend)

**Interfaces:**
- Consumes: 6th CLI positional arg (Task 7).
- Produces: request body key `min_usd` (number, optional).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_api_endpoints.py`:

```python
class TestTraceMinUsd:
    """/api/trace — min_usd threading (Deliverable 2)."""

    def _capture_cmd(self, monkeypatch):
        captured = {}
        def fake_spawn_job(cmd, meta):
            captured["cmd"] = cmd
            captured["meta"] = meta
            return "job-456"
        monkeypatch.setattr(app_module, "spawn_job", fake_spawn_job)
        return captured

    def test_min_usd_appended_when_provided(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/trace",
                            json={"address": "0x1234567890123456789012345678901234567890",
                                  "min_usd": 50})
        assert resp.status_code == 200
        assert captured["cmd"][-1] == "50"

    def test_min_usd_empty_string_when_absent(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/trace",
                            json={"address": "0x1234567890123456789012345678901234567890"})
        assert resp.status_code == 200
        assert captured["cmd"][-1] == ""

    def test_cmd_arg_order_unchanged_ahead_of_min_usd(self, client, monkeypatch):
        captured = self._capture_cmd(monkeypatch)
        resp = client.post("/api/trace",
                            json={"address": "0x1234567890123456789012345678901234567890",
                                  "direction": "backward", "depth": 4, "min_eth": 0.5,
                                  "chain": "arbitrum", "min_usd": 25})
        assert resp.status_code == 200
        cmd = captured["cmd"]
        assert cmd[-6:] == [
            "0x1234567890123456789012345678901234567890",
            "backward", "4", "0.5", "arbitrum", "25",
        ]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_api_endpoints.py -v -k TestTraceMinUsd`
Expected: FAIL — `cmd[-1]` is `"ethereum"` (chain), not `"50"`/`""`, since
`min_usd` isn't appended yet.

- [ ] **Step 3: Implement**

In `dashboard/app.py`, change (`~L493-515`):

```python
@app.post("/api/trace")
def api_trace():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    direction = (data.get("direction") or "forward").strip()
    depth = str(data.get("depth") or 2)
    min_eth = str(data.get("min_eth") or 0.1)
    chain = (data.get("chain") or "ethereum").strip()
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [
        sys.executable, str(PROJECT_DIR / "multi_hop_tracer.py"),
        address, direction, depth, min_eth, chain,
    ]
    job_id = spawn_job(
        cmd,
        {"type": "trace", "address": address, "direction": direction,
         "depth": depth, "min_eth": min_eth, "chain": chain},
    )
    return jsonify({"job_id": job_id})
```
to:
```python
@app.post("/api/trace")
def api_trace():
    data = request.get_json(silent=True) or {}
    address = (data.get("address") or "").strip()
    direction = (data.get("direction") or "forward").strip()
    depth = str(data.get("depth") or 2)
    min_eth = str(data.get("min_eth") or 0.1)
    chain = (data.get("chain") or "ethereum").strip()
    min_usd_raw = data.get("min_usd")  # NEW: Feature3(USD trace)
    min_usd = str(min_usd_raw) if min_usd_raw not in (None, "") else ""  # NEW: Feature3(USD trace)
    if not address:
        return jsonify({"error": "address required"}), 400
    if active_job_count() >= MAX_JOBS:
        return jsonify({"error": "max 3 concurrent jobs — try again shortly"}), 429

    cmd = [
        sys.executable, str(PROJECT_DIR / "multi_hop_tracer.py"),
        address, direction, depth, min_eth, chain, min_usd,  # NEW: Feature3(USD trace)
    ]
    job_id = spawn_job(
        cmd,
        {"type": "trace", "address": address, "direction": direction,
         "depth": depth, "min_eth": min_eth, "chain": chain,
         "min_usd": min_usd},  # NEW: Feature3(USD trace)
    )
    return jsonify({"job_id": job_id})
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_api_endpoints.py -v -k TestTraceMinUsd`
Expected: PASS (3 tests).

- [ ] **Step 5: Run the full API test file to confirm no regressions**

Run: `python -m pytest tests/test_api_endpoints.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add dashboard/app.py tests/test_api_endpoints.py
git commit -m "feat: /api/trace threads optional min_usd into multi_hop_tracer invocation"
```

---

### Task 10: `TraceGraph.jsx` renders USD on edges

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx`
  - `~L65-72` (`formatEdgeAmount`, add `formatUsdAmount`)
  - `~L625-637` (`links.push(...)`)
  - `~L871-874` (tooltip text)
  - `~L882-911` (`pairSummary` + edge label text)

**Interfaces:**
- Consumes: `token`/`usd_value` fields on edge objects from `/api/trace/result` (Task 7).

- [ ] **Step 1: Add `formatUsdAmount` next to `formatEdgeAmount`**

Change (`~L65-72`):

```js
// Edge amounts are ETH (trace weights), not USD — format accordingly
function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}
```
to:
```js
// Edge amounts are ETH/token (trace weights) unless usd_value is present
function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}

// NEW: Feature3(USD trace) — $ formatting for edges/pairs with a known usd_value
function formatUsdAmount(usd) {
  const v = parseFloat(usd) || 0;
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000)     return `$${(v / 1_000).toFixed(1)}K`;
  return `$${v.toFixed(2)}`;
}
```

- [ ] **Step 2: Carry `token`/`usd_value` through `links.push`**

Change (`~L625-637`):

```js
    for (const e of edges) {
      // Backend now properly filters edges by direction, so only forward-relevant
      // edges (outflows) are included for forward traces, and backward-relevant
      // edges (inflows) for backward traces.
      const w = parseFloat(e.weight) || 0;
      if (!nodeMap.has(e.from)) nodeMap.set(e.from, { id: e.from, totalEth: 0 });
      if (!nodeMap.has(e.to))   nodeMap.set(e.to,   { id: e.to,   totalEth: 0 });
      nodeMap.get(e.from).totalEth += w;
      nodeMap.get(e.to).totalEth  += w;
      links.push({ source: e.from, target: e.to, weight: w,
                   tx_hash: e.tx_hash || "", block_time: e.block_time || "",
                   traceDir: e.traceDir || "forward" });
    }
```
to:
```js
    for (const e of edges) {
      // Backend now properly filters edges by direction, so only forward-relevant
      // edges (outflows) are included for forward traces, and backward-relevant
      // edges (inflows) for backward traces.
      const w = parseFloat(e.weight) || 0;
      // NEW: Feature3(USD trace) — usd_value arrives as a CSV string; "" / undefined -> null
      const usd = e.usd_value !== undefined && e.usd_value !== null && e.usd_value !== ""
        ? parseFloat(e.usd_value) : null;
      if (!nodeMap.has(e.from)) nodeMap.set(e.from, { id: e.from, totalEth: 0 });
      if (!nodeMap.has(e.to))   nodeMap.set(e.to,   { id: e.to,   totalEth: 0 });
      nodeMap.get(e.from).totalEth += w;
      nodeMap.get(e.to).totalEth  += w;
      links.push({ source: e.from, target: e.to, weight: w,
                   tx_hash: e.tx_hash || "", block_time: e.block_time || "",
                   traceDir: e.traceDir || "forward",
                   token: e.token || "ETH", usd_value: usd });  // NEW: Feature3(USD trace)
    }
```

- [ ] **Step 3: Show `$` in the hover tooltip when available**

Change (`~L869-874`):

```js
    // ENHANCEMENT 2: hover tooltip — use per-link tx_hash stored on datum
    // (edges.find() would match the wrong row when multiple txs share the same pair)
    link.append("title").text((d) => {
      const tx = d.tx_hash ? `\n${d.tx_hash}` : "";
      return `${d.weight} ETH${tx}`;
    });
```
to:
```js
    // ENHANCEMENT 2: hover tooltip — use per-link tx_hash stored on datum
    // (edges.find() would match the wrong row when multiple txs share the same pair)
    link.append("title").text((d) => {
      const tx = d.tx_hash ? `\n${d.tx_hash}` : "";
      // NEW: Feature3(USD trace) — show $ alongside the native amount when known
      const amount = d.usd_value != null
        ? `${d.weight} ${d.token || "ETH"} (${formatUsdAmount(d.usd_value)})`
        : `${d.weight} ${d.token || "ETH"}`;
      return `${amount}${tx}`;
    });
```

- [ ] **Step 4: Aggregate USD in `pairSummary` and show it in the hover label**

Change (`~L882-911`):

```js
    const pairSummary = new Map();
    const pairRepLinks = [];
    links.forEach((l) => {
      const key = pairKeyOf(l);
      const existing = pairSummary.get(key);
      if (existing) {
        existing.count++;
        existing.totalEth += parseFloat(l.weight) || 0;
      } else {
        pairSummary.set(key, { count: 1, totalEth: parseFloat(l.weight) || 0 });
        pairRepLinks.push({ ...l, _pairKey: key });
      }
    });
```
to:
```js
    const pairSummary = new Map();
    const pairRepLinks = [];
    links.forEach((l) => {
      const key = pairKeyOf(l);
      const existing = pairSummary.get(key);
      const w = parseFloat(l.weight) || 0;
      if (existing) {
        existing.count++;
        existing.totalEth += w;
        // NEW: Feature3(USD trace) — only accumulate USD if every strand so far has it
        existing.totalUsd = (existing.totalUsd != null && l.usd_value != null)
          ? existing.totalUsd + l.usd_value : null;
      } else {
        pairSummary.set(key, { count: 1, totalEth: w, totalUsd: l.usd_value ?? null });  // NEW: Feature3(USD trace)
        pairRepLinks.push({ ...l, _pairKey: key });
      }
    });
```

Then change the label text (`~L907-911`):

```js
      .text((d) => {
        const s = pairSummary.get(d._pairKey) || { count: 1, totalEth: 0 };
        const amt = formatEdgeAmount(s.totalEth, "ETH");
        return s.count > 1 ? `${s.count} tx | ${amt}` : amt;
      });
```
to:
```js
      .text((d) => {
        const s = pairSummary.get(d._pairKey) || { count: 1, totalEth: 0, totalUsd: null };
        // NEW: Feature3(USD trace) — prefer $ when every strand in the pair has usd_value
        const amt = s.totalUsd != null
          ? formatUsdAmount(s.totalUsd)
          : formatEdgeAmount(s.totalEth, d.token || "ETH");
        return s.count > 1 ? `${s.count} tx | ${amt}` : amt;
      });
```

- [ ] **Step 5: Build to verify no syntax errors**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds (exit code 0).

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat: render USD figures on trace edges when usd_value is available"
```

---

### Task 11: `NodeInvestigationPanel.jsx` renders USD inflow/outflow

**Files:**
- Modify: `dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx`
  - `~L58-64` (`fmtEth`, add `fmtUsd`)
  - `~L172-186` (inflow/outflow computation)
  - `~L300-302` (Graph Activity rows)

**Interfaces:**
- Consumes: `usd_value` field on `edges` prop entries (same shape as
  `TraceGraph.jsx` consumes, Task 10).

- [ ] **Step 1: Add `fmtUsd` next to `fmtEth`**

Change (`~L58-64`):

```jsx
// ── Format helpers ──────────────────────────────────────────────────
function fmtEth(v) {
  if (!v && v !== 0) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)}K ETH`
       : v >= 1    ? `${v.toFixed(2)} ETH`
       :             `${v.toFixed(4)} ETH`;
}
```
to:
```jsx
// ── Format helpers ──────────────────────────────────────────────────
function fmtEth(v) {
  if (!v && v !== 0) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)}K ETH`
       : v >= 1    ? `${v.toFixed(2)} ETH`
       :             `${v.toFixed(4)} ETH`;
}

// NEW: Feature3(USD trace) — $ formatting alongside fmtEth
function fmtUsd(v) {
  if (!v && v !== 0) return "—";
  return v >= 1_000_000 ? `$${(v / 1_000_000).toFixed(2)}M`
       : v >= 1_000     ? `$${(v / 1_000).toFixed(2)}K`
       :                  `$${v.toFixed(2)}`;
}
```

- [ ] **Step 2: Compute USD inflow/outflow alongside the ETH totals**

Change (`~L170-180`):

```jsx
  // ── Client-side graph metrics (computed inline, no API) ───────────
  const addr = (address || "").toLowerCase();
  const inEdges  = edges.filter((e) => (e.to   || "").toLowerCase() === addr);
  const outEdges = edges.filter((e) => (e.from || "").toLowerCase() === addr);

  const inflow   = inEdges.reduce((s, e)  => s + (parseFloat(e.weight) || 0), 0);
  const outflow  = outEdges.reduce((s, e) => s + (parseFloat(e.weight) || 0), 0);
  const balance  = inflow - outflow;
  const txCount  = inEdges.length + outEdges.length;
```
to:
```jsx
  // ── Client-side graph metrics (computed inline, no API) ───────────
  const addr = (address || "").toLowerCase();
  const inEdges  = edges.filter((e) => (e.to   || "").toLowerCase() === addr);
  const outEdges = edges.filter((e) => (e.from || "").toLowerCase() === addr);

  const inflow   = inEdges.reduce((s, e)  => s + (parseFloat(e.weight) || 0), 0);
  const outflow  = outEdges.reduce((s, e) => s + (parseFloat(e.weight) || 0), 0);
  const balance  = inflow - outflow;
  const txCount  = inEdges.length + outEdges.length;

  // NEW: Feature3(USD trace) — USD totals, only "available" when every edge
  // in that direction carries a usd_value (otherwise fall back to ETH-only)
  const usdValueOf = (e) =>
    e.usd_value !== undefined && e.usd_value !== null && e.usd_value !== ""
      ? parseFloat(e.usd_value) : null;
  const inUsdAvailable  = inEdges.length > 0  && inEdges.every((e)  => usdValueOf(e) != null);
  const outUsdAvailable = outEdges.length > 0 && outEdges.every((e) => usdValueOf(e) != null);
  const inflowUsd  = inUsdAvailable  ? inEdges.reduce((s, e)  => s + usdValueOf(e), 0)  : null;
  const outflowUsd = outUsdAvailable ? outEdges.reduce((s, e) => s + usdValueOf(e), 0) : null;
```

- [ ] **Step 3: Render `$` figures in the Graph Activity section, falling back to ETH**

Change (`~L298-302`):

```jsx
      {/* GRAPH ACTIVITY (client-side) */}
      <Section title="Graph Activity">
        <Row label="Inflow"   value={fmtEth(inflow)} />
        <Row label="Outflow"  value={fmtEth(outflow)} />
```
to:
```jsx
      {/* GRAPH ACTIVITY (client-side) */}
      <Section title="Graph Activity">
        <Row label="Inflow"
             value={inflowUsd != null ? `${fmtUsd(inflowUsd)} (${fmtEth(inflow)})` : fmtEth(inflow)} />
        <Row label="Outflow"
             value={outflowUsd != null ? `${fmtUsd(outflowUsd)} (${fmtEth(outflow)})` : fmtEth(outflow)} />
```

- [ ] **Step 4: Build to verify no syntax errors**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds (exit code 0).

- [ ] **Step 5: Commit**

```bash
git add dashboard/frontend/src/components/graph/NodeInvestigationPanel.jsx
git commit -m "feat: render USD inflow/outflow in NodeInvestigationPanel when available"
```

---

### Task 12: Final end-to-end verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full Python test suite**

Run: `source /home/digitalhub/work/venv/bin/activate && python -m pytest tests/ -q`
Expected: PASS, 0 failures.

- [ ] **Step 2: Build the frontend**

Run: `cd dashboard/frontend && npx vite build`
Expected: build succeeds, no errors.

- [ ] **Step 3: Manual dashboard smoke check (requires a wallet with real token flow)**

1. `bash dashboard/start.sh` (or `cd dashboard && python app.py`).
2. In the UI, run an Investigate on a known active wallet — confirm the job
   completes and (if the frontend surfaces it) USD figures appear; if not,
   confirm via the saved CSV (`output_{short}_normal.csv` /
   `output_{short}_erc20.csv`) that a `usd_value` column is populated.
3. Run a Trace with a USD threshold set (e.g. `min_usd=50`) on a wallet
   known to interact with USDT/USDC (e.g. a CEX hot wallet) — confirm:
   - `trace_{short}_{direction}.csv` has non-empty `token` values other than
     `"ETH"` and populated `usd_value` values.
   - The graph renders those edges, and hovering shows a `$` figure.
   - `NodeInvestigationPanel` shows `$X (Y ETH)` for that node's inflow/outflow.
4. Run the same Trace with no `min_usd` — confirm the graph and CSV are
   ETH-only, matching pre-change behavior (regression check).

- [ ] **Step 4: Report back**

Summarize: files touched, new CLI flag (`--enrich-usd`) / API params
(`enrich_usd`, `min_usd`) / new CLI positional arg (6th, `min_usd`), and the
test + build output.
