"""
multi_hop_tracer.py
===================
Automated multi-hop fund tracing using breadth-first search.

Follows ETH flows forward (where did money go?) or backward
(where did money come from?) across multiple wallet hops.

Halt hierarchy (cheapest to most expensive):
  1. Known label (cex/defi/bridge/mixer)  → 0 API calls
  2. ENS keyword match                    → 1 RPC call
  3. High-volume threshold (nonce-based)  → 1 API + 1 RPC call
  4. max_nodes limit                      → no API calls
  5. max_depth limit                      → no API calls

Stage 1 — Cross-Chain Bridge Detection:
  When a bridge halt is encountered, the tracer now records the
  full bridge event (amount, timestamp, destination chain) so
  the investigator knows exactly where funds left the chain and
  can continue the trace manually or via Stage 2 (same_address
  matching) when that is built out.

Usage:
    from multi_hop_tracer import MultiHopTracer
    tracer = MultiHopTracer()
    result = tracer.trace("0xADDRESS", max_depth=3, direction="forward")
    tracer.print_trace(result)

CLI:
    python multi_hop_tracer.py <address> [forward|backward] [depth] [min_eth] [chain]
"""

import argparse
import os
import copy  # NEW: TraceCompleteness
import sys
import time
import pandas as pd
import networkx as nx
from collections import deque
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from dotenv import load_dotenv
from web3 import Web3
from core.token_triage import (
    BatchTokenPriceOracle,
    TokenBalanceCache,
    build_token_positions,
    query_candidate_balances,
)

from wallet_investigator import (
    EtherscanClient,
    DataNormalizer,
    LabelEnricher,
    ChainAwareLabelEnricher,  # NEW: ChainAwareLayer1Labels
    get_known_label,  # NEW: ChainAwareLayer1Labels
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

load_dotenv()

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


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
    """Return a price-based ERC-20 USD estimate; ticker labels are ignored."""  # NEW: Feature3(USD trace)
    if price is not None:  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return value_norm * price  # NEW: Feature3(USD trace)
        except (TypeError, ValueError):  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)
    return None  # NEW: Feature3(USD trace)


def _passes_token_usd_filter(value_norm, usd_value, min_token_usd, min_usd):  # NEW: Feature3(USD trace)
    """Only price-verified values can pass a USD threshold."""  # NEW: Feature3(USD trace)
    if usd_value is not None:  # NEW: Feature3(USD trace)
        return usd_value >= min_usd  # NEW: Feature3(USD trace)
    return False  # NEW: TokenTriage - unpriced units are never compared to USD.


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

    # NOTE: usd_value/mask are computed as plain Python lists (via
    # itertuples), not pandas Series/.apply(). When a column mixes real
    # None with float values, assigning through a Series coerces None to
    # NaN (float64 upcast), and `usd_value is None` checks downstream
    # would then silently misfire on NaN. Lists preserve true None.  # NEW: Feature3(USD trace)
    records = list(out.itertuples())  # NEW: Feature3(USD trace)
    usd_values = [  # NEW: Feature3(USD trace)
        _usd_value_or_none(r.value_eth, _priced(r.timeStamp)) for r in records]  # NEW: Feature3(USD trace)
    mask = [  # NEW: Feature3(USD trace)
        _passes_usd_filter(r.value_eth, usd, min_eth, min_usd)  # NEW: Feature3(USD trace)
        for r, usd in zip(records, usd_values)]  # NEW: Feature3(USD trace)
    out["usd_value"] = usd_values  # NEW: Feature3(USD trace)
    return out[mask]  # NEW: Feature3(USD trace)


def filter_token_edges(df, min_usd, min_token_usd, stablecoins, price_fn=None):  # NEW: Feature3(USD trace)
    """Filter token graph edges by contract-address price only.

    Compatibility parameters do not serve as USD valuation fallbacks.
    """  # NEW: Feature3(USD trace)
    if df.empty:  # NEW: Feature3(USD trace)
        out = df.copy()  # NEW: Feature3(USD trace)
        out["usd_value"] = None  # NEW: Feature3(USD trace)
        return out  # NEW: Feature3(USD trace)

    out = df.copy()  # NEW: Feature3(USD trace)

    def _priced(row):  # NEW: Feature3(USD trace)
        try:  # NEW: Feature3(USD trace)
            return price_fn(getattr(row, "contractAddress", ""), row.timeStamp) if price_fn else None  # NEW: Feature3(USD trace)
        except Exception:  # NEW: Feature3(USD trace)
            return None  # NEW: Feature3(USD trace)

    # NOTE: usd_value/mask are computed as plain Python lists (via
    # itertuples), not pandas Series/.apply(). When a column mixes real
    # None with float values, assigning through a Series coerces None to
    # NaN (float64 upcast), and `usd_value is not None` checks downstream
    # would then silently misfire on NaN. Lists preserve true None.  # NEW: Feature3(USD trace)
    records = list(out.itertuples())  # NEW: Feature3(USD trace)
    usd_values = [  # NEW: Feature3(USD trace)
        _token_usd_value(r.tokenSymbol, r.value_norm, _priced(r), stablecoins)  # NEW: Feature3(USD trace)
        for r in records]  # NEW: Feature3(USD trace)
    mask = [  # NEW: Feature3(USD trace)
        _passes_token_usd_filter(r.value_norm, usd, min_token_usd, min_usd)  # NEW: Feature3(USD trace)
        for r, usd in zip(records, usd_values)]  # NEW: Feature3(USD trace)
    out["usd_value"] = usd_values  # NEW: Feature3(USD trace)
    return out[mask]  # NEW: Feature3(USD trace)


# ─────────────────────────────────────────────────────────────────
# VOLUME-AWARE ETHERSCAN CLIENT
# ─────────────────────────────────────────────────────────────────

class VolumeAwareEtherscanClient(EtherscanClient):
    """
    Extends EtherscanClient with a single-page volume probe.
    Used to cheaply detect high-volume contracts/wallets before
    committing to a full transaction fetch.
    """

    def get_normal_transactions_probe(self, address: str) -> list[dict]:
        data = self._get({
            "module":     "account",
            "action":     "txlist",
            "address":    address,
            "startblock": 0,
            "endblock":   99999999,
            "sort":       "desc",
            "offset":     10000,
            "page":       1,
        })
        return data.get("result", []) or []


# ─────────────────────────────────────────────────────────────────
# NODE CLASSIFIER
# ─────────────────────────────────────────────────────────────────

class NodeClassifier:

    HALT_CATEGORIES       = {"cex", "defi", "bridge", "mixer", "high_risk"}
    HIGH_VOLUME_THRESHOLD = 50_000

    CEX_KEYWORDS    = [
        "binance", "bybit", "coinbase", "kraken", "okx",
        "gate.io", "kucoin", "huobi", "bitfinex", "gemini",
        "bitstamp", "crypto.com", "ftx", "bithumb", "upbit",
    ]
    MIXER_KEYWORDS  = ["tornado", "mixer", "tumbler", "wasabi", "coinjoin"]
    BRIDGE_KEYWORDS = [
        "bridge", "hop protocol", "across", "stargate",
        "wormhole", "layerzero", "celer", "multichain", "anyswap",
    ]
    DEFI_KEYWORDS   = [
        "uniswap", "aave", "compound", "curve", "balancer",
        "sushiswap", "1inch", "paraswap", "dydx", "maker",
    ]

    def __init__(
        self,
        enricher:  LabelEnricher,
        w3:        Web3,
        etherscan: VolumeAwareEtherscanClient,
    ):
        self.enricher            = enricher
        self.w3                  = w3
        self.etherscan           = etherscan
        self._contract_cache     = {}
        self.unknown_high_volume = []   # accumulates for end-of-run export

    def classify(self, address: str) -> dict:
        addr       = address.lower()
        label_info = self.enricher.lookup(addr)
        category   = label_info.get("category")
        label      = label_info.get("label") or label_info.get("ens")

        # ── Level 1: KNOWN_LABELS exact match ────────────────────
        if category in self.HALT_CATEGORIES:
            return self._halt(addr, category, label, f"Known {category}: {label}")

        # ── Level 2: ENS keyword match ───────────────────────────
        ens       = (label_info.get("ens") or "").lower()
        ens_label = label_info.get("ens")

        for kw in self.CEX_KEYWORDS:
            if kw in ens:
                return self._halt(addr, "cex", ens_label,
                                  f"ENS identifies as exchange: {ens_label}")
        for kw in self.MIXER_KEYWORDS:
            if kw in ens:
                return self._halt(addr, "mixer", ens_label,
                                  f"ENS identifies as mixer: {ens_label}")
        for kw in self.BRIDGE_KEYWORDS:
            if kw in ens:
                return self._halt(addr, "bridge", ens_label,
                                  f"ENS identifies as bridge: {ens_label}")
        for kw in self.DEFI_KEYWORDS:
            if kw in ens:
                return self._halt(addr, "defi", ens_label,
                                  f"ENS identifies as DeFi: {ens_label}")

        # ── Level 3: Volume probe ────────────────────────────────
        volume_halt = self._check_volume(addr)
        if volume_halt:
            return volume_halt

        # ── Level 4: Contract vs wallet ──────────────────────────
        is_contract = self._is_contract(addr)

        if is_contract and not label:
            return {
                "address":        addr,
                "classification": "unknown_contract",
                "should_expand":  True,
                "reason":         "Unverified contract — trace but flag",
                "label":          label,
            }

        if is_contract and label:
            return self._halt(addr, "known_contract", label, f"Known contract: {label}")

        return {
            "address":        addr,
            "classification": "wallet",
            "should_expand":  True,
            "reason":         "Regular wallet",
            "label":          label,
        }

    def _check_volume(self, addr: str) -> dict | None:
        try:
            is_contract = self._is_contract(addr)

            # ── Probe all three transaction types ─────────────────
            # A wallet can have low normal-tx count but massive internal
            # or ERC-20 volume (e.g. contract-based phishing hubs,
            # high-frequency DEX traders, token distribution contracts).
            # We must probe all three to catch these cases.
            normal_probe   = self.etherscan.get_normal_transactions_probe(addr)
            internal_probe = self._probe_internal(addr)
            erc20_probe    = self._probe_erc20(addr)

            total_probe = len(normal_probe) + len(internal_probe) + len(erc20_probe)

            if total_probe < 10_000:
                return None

            if is_contract:
                self.unknown_high_volume.append({
                    "address": addr,
                    "nonce":   None,
                    "reason":  "high_volume_contract",
                    "chain":   self.etherscan.chain_name,
                })
                print(f"    [!!] UNKNOWN HIGH-VOLUME CONTRACT logged for review: {addr}")
                print(f"         (normal={len(normal_probe):,}  "
                      f"internal={len(internal_probe):,}  "
                      f"erc20={len(erc20_probe):,})")
                return self._halt(
                    addr,
                    "high_volume_infrastructure",
                    "High-volume contract (10k+ txs)",
                    "Contract with 10,000+ transactions — likely infrastructure",
                )

            nonce = self.w3.eth.get_transaction_count(
                Web3.to_checksum_address(addr)
            )

            if nonce > self.HIGH_VOLUME_THRESHOLD:
                self.unknown_high_volume.append({
                    "address": addr,
                    "nonce":   nonce,
                    "reason":  "nonce_threshold",
                    "chain":   self.etherscan.chain_name,
                })
                print(f"    [!!] UNKNOWN HIGH-VOLUME WALLET logged for review: {addr}")
                return self._halt(
                    addr,
                    "high_volume_infrastructure",
                    f"High-volume ({nonce:,} outgoing txs)",
                    f"Nonce={nonce:,} exceeds threshold {self.HIGH_VOLUME_THRESHOLD:,}",
                )

            # Wallet has high combined tx volume but low nonce —
            # likely a recipient-heavy wallet (airdrop target, victim,
            # or ERC-20 heavy trader). Proceed but note the volume.
            if total_probe >= 10_000:
                print(f"    [>>] High combined volume ({total_probe:,} txs across all types) "
                      f"but nonce={nonce:,} — proceeding with caution")
            return None

        except Exception as e:
            # FIX: a probe EXCEPTION (rate-limit / connection blip) is NOT evidence
            # of high volume. Treating it as such (the 0da05fe behaviour) halted the
            # address and non-deterministically dropped already-discovered edges
            # (e.g. the 0x7506→seed inflows). Per fail-safe rule, log and PROCEED;
            # only a SUCCESSFUL probe with genuinely high counts halts (see the
            # _halt calls in the try block above).
            print(f"    [!!] Volume check failed for {addr[:12]}: {e} — proceeding")
            return None

    def _probe_internal(self, addr: str) -> list:
        """Single-page probe of internal transactions — volume check only."""
        try:
            data = self.etherscan._get({
                "module":     "account",
                "action":     "txlistinternal",
                "address":    addr,
                "startblock": 0,
                "endblock":   99999999,
                "sort":       "desc",
                "offset":     10000,
                "page":       1,
            })
            return data.get("result", []) or []
        except Exception:
            return []

    def _probe_erc20(self, addr: str) -> list:
        """Single-page probe of ERC-20 transfers — volume check only."""
        try:
            data = self.etherscan._get({
                "module":     "account",
                "action":     "tokentx",
                "address":    addr,
                "startblock": 0,
                "endblock":   99999999,
                "sort":       "desc",
                "offset":     10000,
                "page":       1,
            })
            return data.get("result", []) or []
        except Exception:
            return []

    def _halt(self, addr, classification, label, reason) -> dict:
        return {
            "address":        addr,
            "classification": classification,
            "should_expand":  False,
            "reason":         reason,
            "label":          label,
        }

    def _is_contract(self, address: str) -> bool:
        if address in self._contract_cache:
            return self._contract_cache[address]
        try:
            code   = self.w3.eth.get_code(Web3.to_checksum_address(address))
            result = code != b'' and len(code) > 2
        except Exception:
            result = False
        self._contract_cache[address] = result
        return result


# ─────────────────────────────────────────────────────────────────
# HOP RECORD
# ─────────────────────────────────────────────────────────────────

def make_hop(
    address, depth, parent, classification, label,
    tx_count, eth_in, eth_out, first_seen, last_seen,
    expansion_halted=False, halt_reason=None,
    spoof_tokens=None,
    cluster_id=None, sanctioned_hit=False, sanctions_proximity=-1,  # NEW: Feature2 + Feature4
) -> dict:
    return {
        "address":          address,
        "depth":            depth,
        "parent":           parent,
        "classification":   classification,
        "label":            label,
        "tx_count":         tx_count,
        "eth_in":           eth_in,
        "eth_out":          eth_out,
        "retention_eth":    eth_in - eth_out,
        "first_seen":       first_seen,
        "last_seen":        last_seen,
        "expansion_halted": expansion_halted,
        "halt_reason":      halt_reason,
        "spoof_tokens":     spoof_tokens or [],
        "cluster_id":       cluster_id,                    # NEW: Feature4
        "sanctioned_hit":   sanctioned_hit,                # NEW: Feature2
        "sanctions_proximity": sanctions_proximity,        # NEW: Feature2
    }


# ─────────────────────────────────────────────────────────────────
# MULTI-HOP TRACER
# ─────────────────────────────────────────────────────────────────

class MultiHopTracer:
    """
    BFS-based multi-hop fund tracer with intelligent halt logic.
    Supports Ethereum and all Etherscan-compatible chains.
    Stage 1 cross-chain bridge detection included.
    """

    def __init__(self, rpc_url: str = None, etherscan_key: str = None,
                 chain: str = "ethereum"):

        if chain not in CHAIN_CONFIG:
            raise ValueError(f"Unknown chain '{chain}'. "
                             f"Supported: {list(CHAIN_CONFIG.keys())}")

        self.chain     = chain
        self.chain_cfg = CHAIN_CONFIG[chain]

        url = rpc_url or os.getenv(self.chain_cfg["rpc_env_var"])
        if not url:
            raise ValueError(
                f"No RPC URL for chain '{chain}'. "
                f"Set {self.chain_cfg['rpc_env_var']} in your .env file."
            )

        self.w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 30}))
        if not self.w3.is_connected():
            raise ConnectionError(f"Cannot connect to {chain} node.")

        print(f"[+] MultiHopTracer connected to {self.chain_cfg['explorer_name']}. "
              f"Block: {self.w3.eth.block_number:,}")

        self.etherscan       = VolumeAwareEtherscanClient(api_key=etherscan_key, chain=chain)
        self.enricher        = ChainAwareLabelEnricher(w3=self.w3, chain=chain)  # NEW: ChainAwareLayer1Labels
        self.normalizer      = DataNormalizer()
        self.classifier      = NodeClassifier(self.enricher, self.w3, self.etherscan)
        self.grapher         = GraphBuilder()
        self.bridge_detector = BridgeDetector(source_chain=chain)
        self.cluster_analyzer = ClusterAnalyzer(self.enricher)  # NEW: Feature4
        self.sanctions_checker = SanctionsChecker()             # NEW: Feature2
        self._price_oracle = None                               # NEW: Feature3(USD trace)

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

    # Maximum records fetched per transaction type per hop during BFS.
    # The seed (depth=0) is always unlimited — it's your investigation target.
    # All downstream hops are capped here. Raise this if you need deeper
    # data on intermediate wallets, but expect longer run times.
    MAX_BFS_RECORDS = 30_000

    @staticmethod
    def _fetch_completeness_entry(address, depth, tx_type, returned, local_limit, requested=True, reason=None):  # NEW: TraceCompleteness
        """Describe local record-cap status without claiming provider completeness."""  # NEW: TraceCompleteness
        limit_reached = bool(requested and local_limit > 0 and returned >= local_limit)  # NEW: TraceCompleteness
        provider_boundary_suspected = False  # NEW: TracePagePagination — trace fetches now request subsequent pages.
        if not requested:  # NEW: TraceCompleteness
            status = "not_requested"  # NEW: TraceCompleteness
        elif limit_reached:  # NEW: TraceCompleteness
            status = "possible_truncation_local_limit_reached"  # NEW: TraceCompleteness
        else:  # NEW: TraceCompleteness
            status = "returned_below_local_limit_provider_completeness_unverified"  # NEW: TraceCompleteness
        return {  # NEW: TraceCompleteness
            "address": address.lower(),  # NEW: TraceCompleteness
            "depth": depth,  # NEW: TraceCompleteness
            "transaction_type": tx_type,  # NEW: TraceCompleteness
            "records_returned": returned if requested else None,  # NEW: TraceCompleteness
            "local_record_limit": local_limit if requested and local_limit > 0 else None,  # NEW: TraceCompleteness
            "local_limit_reached": limit_reached,  # NEW: TraceCompleteness
            "provider_boundary_suspected": provider_boundary_suspected,  # NEW: TraceCompleteness
            "status": status,  # NEW: TraceCompleteness
            "reason": reason,  # NEW: TraceCompleteness
        }  # NEW: TraceCompleteness

    @staticmethod
    def _summarize_fetch_completeness(entries):  # NEW: TraceCompleteness
        """Summarize local caps while keeping provider-level coverage unverified."""  # NEW: TraceCompleteness
        limited = [entry for entry in entries if entry["local_limit_reached"]]  # NEW: TraceCompleteness
        provider_boundary_hits = [  # NEW: TraceCompleteness
            entry for entry in entries if entry.get("provider_boundary_suspected")  # NEW: TraceCompleteness
        ]  # NEW: TraceCompleteness
        requested = [entry for entry in entries if entry["status"] != "not_requested"]  # NEW: TraceCompleteness
        return {  # NEW: TraceCompleteness
            "fetches": len(requested),  # NEW: TraceCompleteness
            "local_limit_hits": len(limited),  # NEW: TraceCompleteness
            "provider_boundary_suspected_hits": len(provider_boundary_hits),  # NEW: TraceCompleteness
            "potentially_incomplete": bool(limited or provider_boundary_hits),  # NEW: TraceCompleteness
            "provider_completeness_verified": False,  # NEW: TraceCompleteness
            "coverage_note": (  # NEW: TraceCompleteness
                "A local record limit was reached for one or more address/type fetches; those results may be truncated. "  # NEW: TraceCompleteness
                "Other below-limit results only show that this tool's cap was not reached; provider-level completeness is not verified."  # NEW: TraceCompleteness
            ),  # NEW: TraceCompleteness
        }  # NEW: TraceCompleteness

    @classmethod
    def _record_cap_for_depth(cls, depth, seed_max_records):
        return seed_max_records if depth == 0 else cls.MAX_BFS_RECORDS

    # ── CORE TRACE ───────────────────────────────────────────────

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
        include_seed_opposite_direction_candidates: bool = False,  # NEW: RouteAmountMatching
        start_block:   int   = 0,
        end_block:     int   = EtherscanClient.TRACE_MAX_BLOCK,
        seed_max_records: int = 0,
        max_token_balance_queries: int = 10,
    ) -> dict:
        if start_block < 0 or end_block < start_block:
            raise ValueError("block range must satisfy 0 <= start_block <= end_block")
        if seed_max_records < 0:
            raise ValueError("seed_max_records cannot be negative")
        if max_token_balance_queries < 0:
            raise ValueError("max_token_balance_queries cannot be negative")
        if min_token_usd < 0:
            raise ValueError("min_token_usd cannot be negative")

        print(f"\n{'='*60}")
        print(f"  MULTI-HOP TRACE")
        print(f"  Seed         : {seed_address}")
        print(f"  Chain        : {self.chain.upper()} ({self.chain_cfg['native_token']})")
        print(f"  Direction    : {direction}")
        print(f"  Seed opposite-direction candidate evidence: "
              f"{'ON' if include_seed_opposite_direction_candidates else 'OFF'}")  # NEW: RouteAmountMatching
        print(f"  Max depth    : {max_depth}")
        print(f"  Min ETH      : {min_eth} {self.chain_cfg['native_token']}")
        print(f"  Min USD      : {'$' + format(min_usd, ',.2f') if min_usd is not None else 'off (ETH-only)'}")  # NEW: Feature3(USD trace)
        print(f"  Token tracing: {'ON (min ${:.0f})'.format(min_token_usd) if trace_tokens else 'OFF'}")
        print(f"  Block range  : {start_block:,}–{end_block:,}")
        print(f"  Seed rec. cap: {seed_max_records:,} (0 = unlimited)")
        print(f"  Vol. limit   : nonce > {NodeClassifier.HIGH_VOLUME_THRESHOLD:,}")
        print(f"  BFS rec. cap : {self.MAX_BFS_RECORDS:,} per tx type per downstream hop")
        print(f"{'='*60}\n")

        seed              = seed_address.lower()
        G                 = nx.DiGraph()
        hops              = {}
        queue             = deque([(seed, 0, None)])
        visited           = set()
        all_bridge_events = []   # Stage 1: accumulate bridge events across all hops
        token_flows       = []   # Complete ERC-20 transfer evidence across all hops
        token_position_rows = []
        token_price_oracle = BatchTokenPriceOracle() if trace_tokens else None
        token_balance_cache = TokenBalanceCache() if trace_tokens else None
        notable_token_addresses = set()
        all_internal_txs  = []   # NEW: Feature4 — collect internal txs for clustering
        seed_candidate_edges = []  # NEW: RouteAmountMatching
        fetch_completeness = []  # NEW: TraceCompleteness

        while queue:
            current_addr, depth, parent = queue.popleft()

            if current_addr in visited:
                continue

            if len(visited) >= max_nodes:
                print(f"  [!!] Max nodes ({max_nodes}) reached — stopping.")
                break

            visited.add(current_addr)

            cl    = self.classifier.classify(current_addr)
            label = cl.get("label")

            print(f"  [Depth {depth}] {current_addr[:12]}...  "
                  f"({cl['classification']}"
                  f"{': ' + label if label else ''})")

            if not cl["should_expand"] and depth > 0:
                hops[current_addr] = make_hop(
                    address=current_addr, depth=depth, parent=parent,
                    classification=cl["classification"], label=label,
                    tx_count=0, eth_in=0.0, eth_out=0.0,
                    first_seen=None, last_seen=None,
                    expansion_halted=True, halt_reason=cl["reason"],
                )
                continue

            if depth > max_depth:
                continue

            # ── Record limit for BFS hops ─────────────────────────
            # The seed is unlimited by default; an explicit seed cap can
            # bound it. Downstream hops always use the BFS cap.
            # The probe fires BEFORE classification, so a wallet that
            # returned <10k across all types in the probe but actually
            # has more (e.g. new activity since probe) can still slip
            # through. The cap is the last safety net.
            fetch_record_cap = self._record_cap_for_depth(depth, seed_max_records)

            time.sleep(sleep_between)
            raw_txs      = self.etherscan.get_normal_transactions_paged(  # NEW: TracePagePagination
                current_addr, start_block=start_block,
                max_records=fetch_record_cap, end_block=end_block)
            raw_internal = self.etherscan.get_internal_transactions_paged(  # NEW: TracePagePagination
                current_addr, start_block=start_block,
                max_records=fetch_record_cap, end_block=end_block)
            fetch_completeness.append(self._fetch_completeness_entry(  # NEW: TraceCompleteness
                current_addr, depth, "normal", len(raw_txs), fetch_record_cap  # NEW: TraceCompleteness
            ))  # NEW: TraceCompleteness
            fetch_completeness.append(self._fetch_completeness_entry(  # NEW: TraceCompleteness
                current_addr, depth, "internal", len(raw_internal), fetch_record_cap  # NEW: TraceCompleteness
            ))  # NEW: TraceCompleteness
            if not raw_txs and not raw_internal:
                fetch_completeness.append(self._fetch_completeness_entry(  # NEW: TraceCompleteness
                    current_addr, depth, "erc20", 0, fetch_record_cap,  # NEW: TraceCompleteness
                    requested=False,  # NEW: TraceCompleteness
                    reason=(  # NEW: TraceCompleteness
                        "disabled_by_trace_tokens" if not trace_tokens  # NEW: TraceCompleteness
                        else "not_fetched_no_native_or_internal_records"  # NEW: TraceCompleteness
                    ),  # NEW: TraceCompleteness
                ))  # NEW: TraceCompleteness
                hops[current_addr] = make_hop(
                    address=current_addr, depth=depth, parent=parent,
                    classification=cl["classification"], label=label,
                    tx_count=0, eth_in=0.0, eth_out=0.0,
                    first_seen=None, last_seen=None,
                )
                continue

            df          = self.normalizer.normal_txs(raw_txs, current_addr)   if raw_txs      else pd.DataFrame()
            internal_df = self.normalizer.internal_txs(raw_internal, current_addr) if raw_internal else pd.DataFrame()

            # NEW: Feature4 — accumulate internal txs for clustering
            if not internal_df.empty:
                all_internal_txs.append(internal_df)

            # ── Combined ETH volume (normal + internal) ───────────
            # Internal txs represent ETH moved via contract calls —
            # critical for DeFi exploits, Tornado Cash withdrawals,
            # and any contract-routed payment.
            eth_in  = df[df["direction"] == "in"]["value_eth"].sum()          if not df.empty          else 0.0
            eth_out = df[df["direction"] == "out"]["value_eth"].sum()         if not df.empty          else 0.0
            eth_in  += internal_df[internal_df["direction"] == "in"]["value_eth"].sum()  if not internal_df.empty else 0.0
            eth_out += internal_df[internal_df["direction"] == "out"]["value_eth"].sum() if not internal_df.empty else 0.0

            first_seen = None
            last_seen  = None
            if not df.empty:
                first_seen = df["timeStamp"].min()
                last_seen  = df["timeStamp"].max()
            if not internal_df.empty:
                first_seen = min(first_seen, internal_df["timeStamp"].min()) if first_seen else internal_df["timeStamp"].min()
                last_seen  = max(last_seen,  internal_df["timeStamp"].max()) if last_seen  else internal_df["timeStamp"].max()

            hops[current_addr] = make_hop(
                address=current_addr, depth=depth, parent=parent,
                classification=cl["classification"], label=label,
                tx_count=len(df) + len(internal_df),
                eth_in=eth_in, eth_out=eth_out,
                first_seen=first_seen, last_seen=last_seen,
            )

            # ── Stage 1: detect bridge deposits at this hop ───────
            # For non-seed hops, scope detection to activity that is
            # causally related to funds received from the parent wallet.
            # This prevents flagging unrelated historical bridge activity
            # on high-volume wallets (e.g. zachxbt's 2024 bridge txs
            # appearing when traced from a 2026 phishing hub).
            if not df.empty:
                received_after  = None
                received_amount = None

                if parent is not None:
                    parent_inflows = df[
                        (df["from"]      == parent.lower()) &
                        (df["direction"] == "in")
                    ].sort_values("timeStamp")

                    if not parent_inflows.empty:
                        received_after  = parent_inflows["timeStamp"].min()
                        received_amount = parent_inflows["value_eth"].sum()

                bridge_events = self.bridge_detector.detect(
                    df, current_addr,
                    received_after=received_after,
                    received_amount=received_amount,
                )
                if not bridge_events.empty:
                    all_bridge_events.append(bridge_events)
                    for _, ev in bridge_events.iterrows():
                        dest = ev["destination_chain"].upper() \
                               if ev["destination_chain"] != "multi" else "MULTI-CHAIN"
                        print(f"    [🌉] BRIDGE DETECTED: {ev['bridge_name']} → "
                              f"{dest}  ({ev['amount_eth']:.5f} {self.chain_cfg['native_token']})")
                        print(f"         Continue trace on {dest} for: {current_addr}")

                # Add normal tx edges to graph
                # FIX: Filter edges by direction — forward traces show only outflows,
                # backward traces show only inflows. This ensures seed stays central.
                sig = filter_eth_edges(  # NEW: Feature3(USD trace)
                    df[df["isError"] == 0], min_eth, min_usd, self._safe_eth_price)  # NEW: Feature3(USD trace)
                if direction == "forward":
                    sig = sig[sig["direction"] == "out"]
                else:  # backward
                    sig = sig[sig["direction"] == "in"]

                if include_seed_opposite_direction_candidates and depth == 0:  # NEW: RouteAmountMatching
                    opposite_direction = "in" if direction == "forward" else "out"  # NEW: RouteAmountMatching
                    opposite_sig = filter_eth_edges(  # NEW: RouteAmountMatching
                        df[df["isError"] == 0], min_eth, min_usd, self._safe_eth_price  # NEW: RouteAmountMatching
                    )  # NEW: RouteAmountMatching
                    opposite_sig = opposite_sig[opposite_sig["direction"] == opposite_direction]  # NEW: RouteAmountMatching
                    for _, tx in opposite_sig.iterrows():  # NEW: RouteAmountMatching
                        if tx["from"] and tx["to"]:  # NEW: RouteAmountMatching
                            seed_candidate_edges.append({  # NEW: RouteAmountMatching
                                "from": tx["from"],  # NEW: RouteAmountMatching
                                "to": tx["to"],  # NEW: RouteAmountMatching
                                "weight": tx["value_eth"],  # NEW: RouteAmountMatching
                                "record": {  # NEW: RouteAmountMatching
                                    "hash": tx["hash"],  # NEW: RouteAmountMatching
                                    "weight": tx["value_eth"],  # NEW: RouteAmountMatching
                                    "block": tx["blockNumber"],  # NEW: RouteAmountMatching
                                    "block_time": tx.get("timeStamp", ""),  # NEW: RouteAmountMatching
                                    "token": "ETH",  # NEW: RouteAmountMatching
                                    "usd_value": tx.get("usd_value"),  # NEW: RouteAmountMatching
                                },  # NEW: RouteAmountMatching
                            })  # NEW: RouteAmountMatching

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

            # ── Add internal tx edges to graph ────────────────────
            # Internal txs carry ETH moved by contracts — DeFi payouts,
            # Tornado Cash withdrawals, multi-sig relays, etc.
            if not internal_df.empty:
                int_sig = filter_eth_edges(  # NEW: Feature3(USD trace)
                    internal_df, min_eth, min_usd, self._safe_eth_price)  # NEW: Feature3(USD trace)
                # FIX: Filter by direction to match forward/backward trace semantics
                if direction == "forward":
                    int_sig = int_sig[int_sig["direction"] == "out"]
                else:  # backward
                    int_sig = int_sig[int_sig["direction"] == "in"]

                if include_seed_opposite_direction_candidates and depth == 0:  # NEW: RouteAmountMatching
                    opposite_direction = "in" if direction == "forward" else "out"  # NEW: RouteAmountMatching
                    opposite_int_sig = filter_eth_edges(  # NEW: RouteAmountMatching
                        internal_df, min_eth, min_usd, self._safe_eth_price  # NEW: RouteAmountMatching
                    )  # NEW: RouteAmountMatching
                    opposite_int_sig = opposite_int_sig[  # NEW: RouteAmountMatching
                        opposite_int_sig["direction"] == opposite_direction  # NEW: RouteAmountMatching
                    ]  # NEW: RouteAmountMatching
                    for _, tx in opposite_int_sig.iterrows():  # NEW: RouteAmountMatching
                        if tx["from"] and tx["to"]:  # NEW: RouteAmountMatching
                            seed_candidate_edges.append({  # NEW: RouteAmountMatching
                                "from": tx["from"],  # NEW: RouteAmountMatching
                                "to": tx["to"],  # NEW: RouteAmountMatching
                                "weight": tx["value_eth"],  # NEW: RouteAmountMatching
                                "record": {  # NEW: RouteAmountMatching
                                    "hash": tx.get("hash", ""),  # NEW: RouteAmountMatching
                                    "weight": tx["value_eth"],  # NEW: RouteAmountMatching
                                    "block": 0,  # NEW: RouteAmountMatching
                                    "block_time": tx.get("timeStamp", ""),  # NEW: RouteAmountMatching
                                    "internal": True,  # NEW: RouteAmountMatching
                                    "token": "ETH",  # NEW: RouteAmountMatching
                                    "usd_value": tx.get("usd_value"),  # NEW: RouteAmountMatching
                                },  # NEW: RouteAmountMatching
                            })  # NEW: RouteAmountMatching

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

            # ── Determine next addresses to queue ─────────────────
            # Follow both normal and internal flows so contract-routed
            # ETH (e.g. Tornado withdrawal → intermediate wallet) is traced.
            if direction == "forward":
                normal_next = (
                    df[(df["direction"] == "out") &
                       (df["value_eth"] >= min_eth) &
                       (df["isError"]   == 0)]["to"].dropna()
                    if not df.empty else pd.Series(dtype=str)
                )
                internal_next = (
                    internal_df[(internal_df["direction"] == "out") &
                                (internal_df["value_eth"] >= min_eth)]["to"].dropna()
                    if not internal_df.empty else pd.Series(dtype=str)
                )
            else:
                normal_next = (
                    df[(df["direction"] == "in") &
                       (df["value_eth"] >= min_eth) &
                       (df["isError"]   == 0)]["from"].dropna()
                    if not df.empty else pd.Series(dtype=str)
                )
                internal_next = (
                    internal_df[(internal_df["direction"] == "in") &
                                (internal_df["value_eth"] >= min_eth)]["from"].dropna()
                    if not internal_df.empty else pd.Series(dtype=str)
                )

            next_addresses = pd.concat([normal_next, internal_next]).unique()

            # ── ERC-20 token follow-through ───────────────────────
            # If trace_tokens=True, fetch ERC-20 transfers at this hop
            # and follow significant token flows to the next wallet.
            # This closes the most common trail-death scenario:
            #   ETH in → Uniswap swap → USDC/USDT out → exchange deposit
            # Without token tracing, the trail dies at the DEX call.
            # With it, we follow the token recipient to the next hop.
            #
            # DEX contracts (Uniswap, 1inch, etc.) are in KNOWN_LABELS
            # as "defi" and will be halted by NodeClassifier at the next
            # depth — so we don't recurse into Uniswap's full history.
            # We DO queue the wallet that RECEIVED the tokens from the DEX.
            erc20_next    = pd.Series(dtype=str)
            spoof_symbols = []   # homoglyph / fake tokens flagged at this hop
            if trace_tokens:
                raw_erc20 = self.etherscan.get_erc20_transfers_paged(  # NEW: TracePagePagination
                    current_addr, start_block=start_block,
                    max_records=fetch_record_cap, end_block=end_block)
                fetch_completeness.append(self._fetch_completeness_entry(  # NEW: TraceCompleteness
                    current_addr, depth, "erc20", len(raw_erc20), fetch_record_cap  # NEW: TraceCompleteness
                ))  # NEW: TraceCompleteness
                if raw_erc20:
                    erc20_df = self.normalizer.erc20_transfers(raw_erc20, current_addr)

                    if not erc20_df.empty:
                        erc20_df = erc20_df.copy()
                        erc20_df["chain"] = self.chain
                        erc20_df["hop_address"] = current_addr
                        erc20_df["hop_depth"] = depth
                        other_addresses = set(
                            erc20_df["from"].dropna().astype(str).str.lower()
                        ) | set(
                            erc20_df["to"].dropna().astype(str).str.lower()
                        )
                        other_addresses.discard(current_addr)
                        local_notable = {
                            address for address in other_addresses
                            if get_known_label(address, chain=self.chain).get("label")
                        }
                        notable_token_addresses.update(local_notable)
                        prices = token_price_oracle.get_prices(
                            self.chain,
                            erc20_df["contractAddress"].dropna().astype(str).unique().tolist(),
                        )
                        position_records = build_token_positions(
                            erc20_df,
                            prices=prices,
                            notable_addresses=local_notable,
                            min_candidate_usd=Decimal(str(min_token_usd)),
                        )
                        fetch_scope_status = (
                            "local_cap_reached"
                            if fetch_record_cap and len(raw_erc20) >= fetch_record_cap
                            else "bounded_range"
                            if (
                                start_block > 0
                                or end_block < EtherscanClient.TRACE_MAX_BLOCK
                            )
                            else "pagination_exhausted_provider_unverified"
                        )
                        for position in position_records:
                            position["start_block"] = start_block
                            position["end_block"] = end_block
                            position["history_scope_status"] = fetch_scope_status
                        token_position_rows.extend(position_records)
                        positions_by_contract = {
                            row["contract_address"]: row for row in position_records
                        }
                        erc20_df["is_candidate"] = erc20_df["contractAddress"].map(
                            lambda contract: bool(
                                positions_by_contract.get(str(contract).lower(), {}).get("candidate")
                            )
                        )
                        erc20_df["candidate_reasons"] = erc20_df["contractAddress"].map(
                            lambda contract: ";".join(
                                positions_by_contract.get(str(contract).lower(), {}).get(
                                    "candidate_reasons", []
                                )
                            )
                        )
                        erc20_df["price_usd"] = erc20_df["contractAddress"].map(
                            lambda contract: positions_by_contract.get(
                                str(contract).lower(), {}
                            ).get("price_usd")
                        )
                        erc20_df["price_status"] = erc20_df["contractAddress"].map(
                            lambda contract: positions_by_contract.get(
                                str(contract).lower(), {}
                            ).get("price_status", "unpriced")
                        )
                        erc20_df["metadata_risk"] = erc20_df["contractAddress"].map(
                            lambda contract: positions_by_contract.get(
                                str(contract).lower(), {}
                            ).get("metadata_risk")
                        )
                        erc20_df["evidence_status"] = "retained"
                        token_flows.append(erc20_df)

                        for position in position_records:
                            if position["metadata_risk"]:
                                contract_rows = erc20_df[
                                    erc20_df["contractAddress"]
                                    == position["contract_address"]
                                ]
                                sent_rows = contract_rows[
                                    contract_rows["direction"] == "out"
                                ]
                                recv_rows = contract_rows[
                                    contract_rows["direction"] == "in"
                                ]
                                metadata_flag = {
                                    "symbol": position["token_symbol"],
                                    "contract_address": position["contract_address"],
                                    "metadata_risk": position["metadata_risk"],
                                    "sent_count": len(sent_rows),
                                    "recv_count": len(recv_rows),
                                    "sent_vol": float(
                                        sent_rows["value_norm"].fillna(0).sum()
                                    ),
                                    "recv_vol": float(
                                        recv_rows["value_norm"].fillna(0).sum()
                                    ),
                                    "role": (
                                        "Outbound transfers observed; token intent "
                                        "and recipient impact are unverified."
                                        if len(sent_rows)
                                        else "Inbound transfers observed; token intent "
                                        "and recipient impact are unverified."
                                    ),
                                    "icon": "⚠️",
                                }
                                spoof_symbols.append(metadata_flag)
                                print(
                                    f"    [⚠️ TOKEN METADATA] "
                                    f"{position['token_symbol']!r} "
                                    f"({position['contract_address']}) "
                                    f"{position['metadata_risk']}; "
                                    f"out={len(sent_rows)} in={len(recv_rows)}"
                                )

                        trace_contracts = {
                            position["contract_address"]
                            for position in position_records
                            if position["trace_expansion_eligible"]
                        }
                        sig_erc20 = erc20_df[
                            erc20_df["contractAddress"].isin(trace_contracts)
                        ]

                        if include_seed_opposite_direction_candidates and depth == 0:  # NEW: RouteAmountMatching
                            opposite_direction = "in" if direction == "forward" else "out"  # NEW: RouteAmountMatching
                            opposite_token_rows = sig_erc20[  # NEW: RouteAmountMatching
                                sig_erc20["direction"] == opposite_direction  # NEW: RouteAmountMatching
                            ]  # NEW: RouteAmountMatching
                            for _, tx in opposite_token_rows.iterrows():  # NEW: RouteAmountMatching
                                if tx["from"] and tx["to"]:  # NEW: RouteAmountMatching
                                    seed_candidate_edges.append({  # NEW: RouteAmountMatching
                                        "from": tx["from"],  # NEW: RouteAmountMatching
                                        "to": tx["to"],  # NEW: RouteAmountMatching
                                        "weight": tx["value_norm"],  # NEW: RouteAmountMatching
                                        "token": tx.get("tokenSymbol", "ERC20"),  # NEW: RouteAmountMatching
                                        "contract_address": tx.get("contractAddress"),  # NEW: RouteAmountMatching
                                        "record": {  # NEW: RouteAmountMatching
                                            "hash": tx.get("hash", ""),  # NEW: RouteAmountMatching
                                            "weight": tx["value_norm"],  # NEW: RouteAmountMatching
                                            "block": 0,  # NEW: RouteAmountMatching
                                            "block_time": tx.get("timeStamp", ""),  # NEW: RouteAmountMatching
                                            "token": tx.get("tokenSymbol", "ERC20"),  # NEW: RouteAmountMatching
                                            "contract_address": tx.get("contractAddress"),  # NEW: RouteAmountMatching
                                            "usd_value": tx.get("usd_value"),  # NEW: RouteAmountMatching
                                        },  # NEW: RouteAmountMatching
                                    })  # NEW: RouteAmountMatching

                        # NEW: Feature3(USD trace) — render legitimate token
                        # transfers as graph edges once USD filtering is
                        # active, so stablecoin/token flow is visible in the
                        # rendered graph (previously used only for BFS
                        # traversal + the token_flows summary table above).
                        if min_usd is not None and not sig_erc20.empty:  # NEW: Feature3(USD trace)
                            tok_dir = sig_erc20[  # NEW: Feature3(USD trace)
                                sig_erc20["direction"] == ("out" if direction == "forward" else "in")]  # NEW: Feature3(USD trace)
                            tok_sig = filter_token_edges(  # NEW: Feature3(USD trace)
                                tok_dir, min_usd, min_token_usd, set(), self._safe_token_price)  # NEW: Feature3(USD trace)
                            for _, tx in tok_sig.iterrows():  # NEW: Feature3(USD trace)
                                if tx["from"] and tx["to"]:  # NEW: Feature3(USD trace)
                                    tok_record = {  # NEW: Feature3(USD trace)
                                        "hash":       tx.get("hash", ""),  # NEW: Feature3(USD trace)
                                        "weight":     tx["value_norm"],  # NEW: Feature3(USD trace)
                                        "block":      0,  # NEW: Feature3(USD trace)
                                        "block_time": tx.get("timeStamp", ""),  # NEW: Feature3(USD trace)
                                        "token":      tx.get("tokenSymbol", "ERC20"),  # NEW: Feature3(USD trace)
                                        "contract_address": tx.get("contractAddress"),  # NEW: RouteAmountMatching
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

                        if not sig_erc20.empty:
                            for contract, grp in sig_erc20.groupby("contractAddress"):
                                total_out = grp[grp["direction"] == "out"]["value_norm"].sum()
                                total_in  = grp[grp["direction"] == "in"]["value_norm"].sum()
                                if total_out > 0:
                                    symbol = grp["tokenSymbol"].iloc[0]
                                    print(
                                        f"    [🪙] TOKEN: {symbol} ({contract}) "
                                        f"out={total_out:,.2f} in={total_in:,.2f}"
                                    )

                        # Queue wallets that received tokens OUT from this wallet
                        # Skip DEX/bridge/CEX contracts — NodeClassifier halts them
                        if direction == "forward":
                            erc20_next = sig_erc20[
                                sig_erc20["direction"] == "out"
                            ]["to"].dropna()
                        else:
                            erc20_next = sig_erc20[
                                sig_erc20["direction"] == "in"
                            ]["from"].dropna()
            else:  # NEW: TraceCompleteness
                fetch_completeness.append(self._fetch_completeness_entry(  # NEW: TraceCompleteness
                    current_addr, depth, "erc20", 0, fetch_record_cap,  # NEW: TraceCompleteness
                    requested=False, reason="disabled_by_trace_tokens"  # NEW: TraceCompleteness
                ))  # NEW: TraceCompleteness

            all_next = pd.concat([
                pd.Series(next_addresses, dtype=str),
                erc20_next,
            ]).unique()

            # Back-patch spoof tokens into the hop record now that ERC-20 is processed
            if spoof_symbols and current_addr in hops:
                hops[current_addr]["spoof_tokens"] = spoof_symbols

            for next_addr in all_next:
                if next_addr and next_addr not in visited:
                    queue.append((next_addr, depth + 1, current_addr))

        # ── Enrich graph nodes from cache only (no extra RPC) ─────
        for node in G.nodes():
            info = self.enricher._cache.get(node.lower())
            if info is None:
                info = get_known_label(node, chain=self.chain)  # NEW: ChainAwareLayer1Labels
                if info:
                    info = {
                        "label":    info["label"],
                        "is_cex":   info["category"] == "cex",
                        "is_mixer": info["category"] == "mixer",
                    }
                else:
                    info = {}
            G.nodes[node]["label"]    = info.get("label") or info.get("ens") or ""
            G.nodes[node]["is_cex"]   = info.get("is_cex", False)
            G.nodes[node]["is_mixer"] = info.get("is_mixer", False)

        hops_df            = pd.DataFrame(list(hops.values()))
        combined_bridge_df = (
            pd.concat(all_bridge_events, ignore_index=True)
            if all_bridge_events else pd.DataFrame()
        )
        combined_token_df  = (
            pd.concat(token_flows, ignore_index=True)
            if token_flows else pd.DataFrame()
        )
        token_positions, token_balance_query_summary = (
            query_candidate_balances(
                token_position_rows,
                client=self.etherscan,
                cache=token_balance_cache,
                max_queries=max_token_balance_queries,
                supported_chains=ETHERSCAN_ALLOWED_CHAINS,
            )
            if trace_tokens
            else ([], {
                "queried": 0, "cached": 0, "skipped": 0,
                "deferred": 0, "deferred_daily_budget": 0,
                "unsupported_chain": 0, "failed": 0, "selected": 0,
                "candidate_count": 0, "balance_eligible_count": 0,
                "daily_query_limit": TokenBalanceCache.DAILY_QUERY_LIMIT,
            })
        )

        # NEW: Feature4 + Feature2 — Enrich hops_df with clusters and sanctions
        if not hops_df.empty:
            # ── Clustering (Feature 4) ───────────────────────────
            combined_internal_df = (
                pd.concat(all_internal_txs, ignore_index=True)
                if all_internal_txs else pd.DataFrame()
            )
            if not combined_internal_df.empty:
                clusters = self.cluster_analyzer.build_clusters(combined_internal_df)
                hops_df["cluster_id"] = hops_df["address"].apply(
                    lambda a: clusters.get(a.lower(), None)
                )
                print(f"  [📊] Clustering: {len(clusters)} addresses in {len(set(clusters.values()))} clusters")
            else:
                hops_df["cluster_id"] = None

            # ── Sanctions screening (Feature 2) ───────────────────
            hops_df = self.sanctions_checker.check_df(hops_df, "address")
            hops_df["sanctions_proximity"] = hops_df["address"].apply(
                lambda a: self.sanctions_checker.degrees_from_sanctioned(G, a)
            )
            hits = hops_df["sanctioned_hit"].sum()
            if hits > 0:
                print(f"  [🚨] Sanctions screening: {int(hits)} direct hit(s) on OFAC SDN list")

        summary = self._build_summary(
            seed, hops_df, G, combined_token_df, token_positions=token_positions
        )
        summary["token_balance_queries"] = token_balance_query_summary
        summary["token_price_states"] = {
            status: sum(
                1 for position in token_positions
                if position.get("price_status") == status
            )
            for status in ("available", "unpriced", "stale", "failed")
        }
        peel_chain_result  = self._assess_trace_peel_chains(G, hops_df)  # NEW: PeelChainEvidence

        # ── Export unknown high-volume addresses ──────────────────
        unknown_hv = self.classifier.unknown_high_volume
        if unknown_hv:
            hv_df  = pd.DataFrame(unknown_hv).drop_duplicates(subset="address")
            short  = f"{seed_address[:8]}...{seed_address[-4:]}"
            hv_dir = os.path.join(_SCRIPT_DIR, short)
            os.makedirs(hv_dir, exist_ok=True)
            hv_path = os.path.join(hv_dir, f"unknown_high_volume_{self.chain}.csv")

            # Add explorer URL column to CSV for easy lookup
            explorer_base = {
                "ethereum": "https://etherscan.io/address/",
                "arbitrum": "https://arbiscan.io/address/",
                "base":     "https://basescan.org/address/",
                "optimism": "https://optimistic.etherscan.io/address/",
                "polygon":  "https://polygonscan.com/address/",
                "bsc":      "https://bscscan.com/address/",
                "avalanche":"https://snowscan.xyz/address/",
            }
            base_url = explorer_base.get(self.chain, "https://etherscan.io/address/")
            hv_df["explorer_url"] = hv_df["address"].apply(lambda a: f"{base_url}{a}")

            if os.path.exists(hv_path):
                existing = pd.read_csv(hv_path)
                hv_df    = (
                    pd.concat([existing, hv_df], ignore_index=True)
                    .drop_duplicates(subset="address")
                )

            hv_df.to_csv(hv_path, index=False)
            print(f"\n[+] {len(unknown_hv)} unknown high-volume address(es) logged.")
            print(f"    Saved to : {hv_path}")
            print(f"    Review each — if identified, add to KNOWN_LABELS like:")
            print(f"    \"0xADDRESS\": {{\"label\": \"Name\", \"category\": \"cex|defi|bridge|mixer\"}},")
            print()
            for entry in unknown_hv:
                nonce_str = f"nonce={entry['nonce']:,}" if entry["nonce"] else "contract"
                print(f"    {base_url}{entry['address']}  ({nonce_str})")

        candidate_graph = self._candidate_matching_graph(G)  # NEW: TraceCompleteness
        if include_seed_opposite_direction_candidates:  # NEW: RouteAmountMatching
            self._add_candidate_evidence_edges(candidate_graph, seed_candidate_edges)  # NEW: RouteAmountMatching
        route_paths = self.find_paths_to_exchanges(G, seed)  # NEW: RouteAmountMatching
        all_path_candidates = self.find_two_edge_amount_candidates(candidate_graph)  # NEW: RouteAmountMatching
        fetch_completeness_summary = self._summarize_fetch_completeness(fetch_completeness)  # NEW: TraceCompleteness
        block_range_limited = (
            start_block > 0 or end_block < EtherscanClient.TRACE_MAX_BLOCK
        )
        fetch_completeness_summary["block_range_limited"] = block_range_limited
        if block_range_limited:
            fetch_completeness_summary["potentially_incomplete"] = True
            fetch_completeness_summary["coverage_note"] += (
                " The requested block range excludes activity outside its bounds."
            )
        token_triage_coverage = _token_triage_coverage(
            trace_tokens, fetch_completeness, start_block, end_block
        )
        token_triage_status = token_triage_coverage["status"]
        summary["token_triage"] = {
            **token_triage_coverage,
            "transfer_event_count": (
                len(combined_token_df)
                if token_triage_status == "available" else None
            ),
            "position_count": (
                len(token_positions)
                if token_triage_status == "available" else None
            ),
            "balance_queries": token_balance_query_summary,
            "price_states": summary["token_price_states"],
        }
        return {
            "seed":                seed,
            "chain":               self.chain,
            "direction":           direction,
            "hops":                hops_df,
            "graph":               G,
            "summary":             summary,
            "bridge_events":       combined_bridge_df,
            "token_flows":         combined_token_df,
            "token_positions":    token_positions,
            "token_balance_queries": token_balance_query_summary,
            "token_price_states": summary["token_price_states"],
            "token_triage_status": token_triage_status,
            "token_triage_coverage": token_triage_coverage,
            "peel_chain_evidence": peel_chain_result["assessments"],  # NEW: PeelChainEvidence
            "peel_chain_cycles_excluded": peel_chain_result["cycles_excluded"],  # NEW: PeelChainEvidence
            "exchange_paths": route_paths,  # NEW: RouteAmountMatching
            "two_edge_amount_candidates": all_path_candidates,  # NEW: RouteAmountMatching
            "candidate_evidence_scope": (  # NEW: RouteAmountMatching
                "trace_direction_plus_opposite_seed_edges"  # NEW: RouteAmountMatching
                if include_seed_opposite_direction_candidates  # NEW: RouteAmountMatching
                else "trace_direction_only"  # NEW: RouteAmountMatching
            ),  # NEW: RouteAmountMatching
            "fetch_completeness": {  # NEW: TraceCompleteness
                **fetch_completeness_summary,  # NEW: TraceCompleteness
                "by_address_and_type": fetch_completeness,  # NEW: TraceCompleteness
            },  # NEW: TraceCompleteness
            "fetch_scope": {
                "start_block": start_block,
                "end_block": end_block,
                "seed_record_cap_per_type": seed_max_records,
                "downstream_record_cap_per_type": self.MAX_BFS_RECORDS,
                "trace_tokens": trace_tokens,
            },
            "unknown_high_volume": pd.DataFrame(unknown_hv).drop_duplicates(subset="address")
                                   if unknown_hv else pd.DataFrame(),
        }

    # ── PEEL CHAIN DETECTOR ──────────────────────────────────────

    def detect_peel_chain(self, G, hops_df, min_length=3):
        # NEW: PeelChainEvidence — graph topology alone does not establish intent.
        """Return linear topology candidates; this is not proof of peel activity."""
        chains           = []
        peel_candidates  = []
        visited_in_chain = set()

        for node in G.nodes():
            hop      = hops_df[hops_df["address"] == node]
            if hop.empty:
                continue
            tx_count = hop.iloc[0].get("tx_count", 999)
            if G.in_degree(node) == 1 and G.out_degree(node) == 1 and tx_count <= 10:
                peel_candidates.append(node)

        for start in peel_candidates:
            if start in visited_in_chain:
                continue

            chain_start = start
            while True:
                preds = list(G.predecessors(chain_start))
                if len(preds) != 1:
                    break
                pred = preds[0]
                if G.in_degree(pred) != 1 or G.out_degree(pred) != 1:
                    break
                chain_start = pred

            chain   = [chain_start]
            current = chain_start
            while True:
                succs = list(G.successors(current))
                if len(succs) != 1:
                    break
                nxt = succs[0]
                if nxt in chain:
                    break
                chain.append(nxt)
                current = nxt

            if len(chain) >= min_length:
                for node in chain:
                    visited_in_chain.add(node)
                chains.append(chain)

        return chains

    def _assess_trace_peel_chains(self, G, hops_df, min_length=3, max_tx_count=10):  # NEW: PeelChainEvidence
        """Assess acyclic linear candidates while excluding cycle-only topology."""  # NEW: PeelChainEvidence
        cyclic_nodes = set()  # NEW: PeelChainEvidence
        for component in nx.strongly_connected_components(G):  # NEW: PeelChainEvidence
            if len(component) > 1 or any(G.has_edge(node, node) for node in component):  # NEW: PeelChainEvidence
                cyclic_nodes.update(component)  # NEW: PeelChainEvidence
        candidate_graph = G.subgraph(set(G.nodes()) - cyclic_nodes).copy()  # NEW: PeelChainEvidence
        chains = self.detect_peel_chain(candidate_graph, hops_df, min_length=min_length)  # NEW: PeelChainEvidence
        assessments = self.assess_peel_chain_evidence(  # NEW: PeelChainEvidence
            G, chains, hops_df, max_tx_count=max_tx_count  # NEW: PeelChainEvidence
        )  # NEW: PeelChainEvidence
        if cyclic_nodes:  # NEW: PeelChainEvidence
            for assessment in assessments:  # NEW: PeelChainEvidence
                chain_nodes = set(assessment["chain"])  # NEW: PeelChainEvidence
                touches_excluded_cycle = any(  # NEW: PeelChainEvidence
                    neighbor in cyclic_nodes  # NEW: PeelChainEvidence
                    for node in chain_nodes  # NEW: PeelChainEvidence
                    for neighbor in (*G.predecessors(node), *G.successors(node))  # NEW: PeelChainEvidence
                )  # NEW: PeelChainEvidence
                assessment["cycle_nodes_excluded"] = touches_excluded_cycle  # NEW: PeelChainEvidence
                if touches_excluded_cycle:  # NEW: PeelChainEvidence
                    assessment["interpretation"] += (  # NEW: PeelChainEvidence
                        " Adjacent cyclic graph nodes were excluded from candidate detection."  # NEW: PeelChainEvidence
                    )  # NEW: PeelChainEvidence
        return {  # NEW: PeelChainEvidence
            "assessments": assessments,  # NEW: PeelChainEvidence
            "cycles_excluded": len(cyclic_nodes),  # NEW: PeelChainEvidence
        }  # NEW: PeelChainEvidence

    def assess_peel_chain_evidence(self, G, chains, hops_df, max_tx_count=10):  # NEW: PeelChainEvidence
        """Summarize activity and observed transaction evidence for topology candidates."""  # NEW: PeelChainEvidence
        hop_rows = {}  # NEW: PeelChainEvidence
        for _, hop in hops_df.iterrows():  # NEW: PeelChainEvidence
            address = hop.get("address")  # NEW: PeelChainEvidence
            if address not in hop_rows:  # NEW: PeelChainEvidence
                hop_rows[address] = hop  # NEW: PeelChainEvidence

        assessments = []  # NEW: PeelChainEvidence
        for chain in chains:  # NEW: PeelChainEvidence
            edge_evidence = []  # NEW: PeelChainEvidence
            all_edges_have_hashes = len(chain) > 1  # NEW: PeelChainEvidence
            for source, destination in zip(chain, chain[1:]):  # NEW: PeelChainEvidence
                edge = G.edges.get((source, destination), {})  # NEW: PeelChainEvidence
                transactions = edge.get("transactions", []) or []  # NEW: PeelChainEvidence
                observed_transactions = [  # NEW: PeelChainEvidence
                    {  # NEW: PeelChainEvidence
                        "tx_hash": tx.get("hash") or tx.get("tx_hash"),  # NEW: PeelChainEvidence
                        "block_time": tx.get("block_time"),  # NEW: PeelChainEvidence
                        "amount": tx.get("weight"),  # NEW: PeelChainEvidence
                        "asset": tx.get("token"),  # NEW: PeelChainEvidence
                    }  # NEW: PeelChainEvidence
                    for tx in transactions  # NEW: PeelChainEvidence
                    if isinstance(tx, dict)  # NEW: PeelChainEvidence
                ]  # NEW: PeelChainEvidence
                has_hash = any(tx["tx_hash"] for tx in observed_transactions)  # NEW: PeelChainEvidence
                all_edges_have_hashes = all_edges_have_hashes and has_hash  # NEW: PeelChainEvidence
                edge_evidence.append({  # NEW: PeelChainEvidence
                    "from": source,  # NEW: PeelChainEvidence
                    "to": destination,  # NEW: PeelChainEvidence
                    "transactions": observed_transactions,  # NEW: PeelChainEvidence
                    "transaction_hash_observed": has_hash,  # NEW: PeelChainEvidence
                })  # NEW: PeelChainEvidence

            forwarding_wallets = []  # NEW: PeelChainEvidence
            activity_statuses = []  # NEW: PeelChainEvidence
            for address in chain:  # NEW: PeelChainEvidence
                if G.in_degree(address) == 0 or G.out_degree(address) == 0:  # NEW: PeelChainEvidence
                    continue  # NEW: PeelChainEvidence
                hop = hop_rows.get(address)  # NEW: PeelChainEvidence
                raw_tx_count = hop.get("tx_count") if hop is not None else None  # NEW: PeelChainEvidence
                try:  # NEW: PeelChainEvidence
                    tx_count = int(raw_tx_count)  # NEW: PeelChainEvidence
                except (TypeError, ValueError):  # NEW: PeelChainEvidence
                    tx_count = None  # NEW: PeelChainEvidence
                if tx_count is None:  # NEW: PeelChainEvidence
                    status = "unknown"  # NEW: PeelChainEvidence
                elif tx_count > max_tx_count:  # NEW: PeelChainEvidence
                    status = "above_threshold"  # NEW: PeelChainEvidence
                else:  # NEW: PeelChainEvidence
                    status = "within_threshold"  # NEW: PeelChainEvidence
                activity_statuses.append(status)  # NEW: PeelChainEvidence
                forwarding_wallets.append({  # NEW: PeelChainEvidence
                    "address": address,  # NEW: PeelChainEvidence
                    "tx_count": tx_count,  # NEW: PeelChainEvidence
                    "activity_status": status,  # NEW: PeelChainEvidence
                })  # NEW: PeelChainEvidence

            if "above_threshold" in activity_statuses:  # NEW: PeelChainEvidence
                activity_status = "above_threshold"  # NEW: PeelChainEvidence
            elif "unknown" in activity_statuses:  # NEW: PeelChainEvidence
                activity_status = "unknown"  # NEW: PeelChainEvidence
            else:  # NEW: PeelChainEvidence
                activity_status = "within_threshold"  # NEW: PeelChainEvidence
            assessments.append({  # NEW: PeelChainEvidence
                "chain": list(chain),  # NEW: PeelChainEvidence
                "forwarding_wallets": forwarding_wallets,  # NEW: PeelChainEvidence
                "activity_status": activity_status,  # NEW: PeelChainEvidence
                "transaction_evidence_status": (  # NEW: PeelChainEvidence
                    "at_least_one_hash_per_edge"  # NEW: PeelChainEvidence
                    if all_edges_have_hashes else "missing_edge_transaction_hash"  # NEW: PeelChainEvidence
                ),  # NEW: PeelChainEvidence
                "edges": edge_evidence,  # NEW: PeelChainEvidence
                "interpretation": (  # NEW: PeelChainEvidence
                    "Evidence describes observed topology and transactions only; "  # NEW: PeelChainEvidence
                    "it does not establish peel intent or continuous fund identity."  # NEW: PeelChainEvidence
                ),  # NEW: PeelChainEvidence
            })  # NEW: PeelChainEvidence
        return assessments  # NEW: PeelChainEvidence

    # ── PATH FINDER ──────────────────────────────────────────────

    def _native_edge_weight(self, G, u, v):  # NEW: Feature3(USD trace)
        """Native-token (ETH) portion of an edge's weight, ignoring any
        token/stablecoin transfers that share the same (u, v) pair. G is a
        simple DiGraph (one edge slot per pair); when min_usd is set, an
        ETH transfer and a token transfer between the same pair merge into
        one edge, and the edge's aggregate `weight`/`token` attributes no
        longer represent a single denomination. This sums only the
        transactions actually denominated in the native token, so aggregate
        consumers (find_paths_to_exchanges) aren't corrupted by mixed
        transfers. When min_usd is None (the default), every edge is
        ETH-only and this is exactly equivalent to reading `weight`
        directly — no behavior change from before this feature."""  # NEW: Feature3(USD trace)
        edge = G.edges.get((u, v))  # NEW: Feature3(USD trace)
        if not edge:  # NEW: Feature3(USD trace)
            return 0.0  # NEW: Feature3(USD trace)
        transactions = edge.get("transactions")  # NEW: Feature3(USD trace)
        if transactions:  # NEW: Feature3(USD trace)
            return sum(  # NEW: Feature3(USD trace)
                tx.get("weight", 0.0) for tx in transactions  # NEW: Feature3(USD trace)
                if tx.get("token", "ETH") == "ETH"  # NEW: Feature3(USD trace)
            )  # NEW: Feature3(USD trace)
        if edge.get("token", "ETH") == "ETH":  # NEW: Feature3(USD trace)
            return edge.get("weight", 0.0)  # NEW: Feature3(USD trace)
        return 0.0  # NEW: Feature3(USD trace)

    @staticmethod
    def _route_chronology(G, path):  # NEW: RouteChronology
        """Assess timestamp ordering across path edges without asserting fund continuity."""  # NEW: RouteChronology
        edge_times = []  # NEW: RouteChronology
        for index in range(len(path) - 1):  # NEW: RouteChronology
            edge = G.edges.get((path[index], path[index + 1]), {})  # NEW: RouteChronology
            transactions = edge.get("transactions")  # NEW: RouteChronology
            if not transactions:  # NEW: RouteChronology
                return {"status": "unknown", "start": None, "end": None, "evidence": []}  # NEW: RouteChronology
            times = []  # NEW: RouteChronology
            for transaction in transactions:  # NEW: RouteChronology
                if not isinstance(transaction, dict):  # NEW: RouteChronology
                    return {"status": "unknown", "start": None, "end": None, "evidence": []}  # NEW: RouteChronology
                value = transaction.get("block_time")  # NEW: RouteChronology
                if value is None or value == "":  # NEW: RouteChronology
                    continue  # NEW: RouteChronology
                if isinstance(value, (int, float)):  # NEW: RouteChronology
                    parsed = pd.to_datetime(value, unit="s", utc=True, errors="coerce")  # NEW: RouteChronology
                else:  # NEW: RouteChronology
                    parsed = pd.to_datetime(value, utc=True, errors="coerce")  # NEW: RouteChronology
                if not pd.isna(parsed):  # NEW: RouteChronology
                    times.append((parsed, transaction))  # NEW: RouteChronology
            if len(times) != len(transactions) or not times:  # NEW: RouteChronology
                return {"status": "unknown", "start": None, "end": None, "evidence": []}  # NEW: RouteChronology
            edge_times.append(sorted(times, key=lambda item: item[0]))  # NEW: RouteChronology
        if not edge_times:  # NEW: RouteChronology
            return {"status": "unknown", "start": None, "end": None, "evidence": []}  # NEW: RouteChronology
        selected_transactions = []  # NEW: RouteChronology
        earliest_allowed = None  # NEW: RouteChronology
        for times in edge_times:  # NEW: RouteChronology
            viable = [item for item in times if earliest_allowed is None or item[0] >= earliest_allowed]  # NEW: RouteChronology
            if not viable:  # NEW: RouteChronology
                return {"status": "not_supported", "start": None, "end": None, "evidence": []}  # NEW: RouteChronology
            earliest_allowed, transaction = viable[0]  # NEW: RouteChronology
            selected_transactions.append((earliest_allowed, transaction))  # NEW: RouteChronology
        return {  # NEW: RouteChronology
            "status": "temporally_plausible",  # NEW: RouteChronology
            "start": selected_transactions[0][0].isoformat(),  # NEW: RouteChronology
            "end": selected_transactions[-1][0].isoformat(),  # NEW: RouteChronology
            "evidence": [  # NEW: RouteChronology
                {  # NEW: RouteChronology
                    "from": path[index],  # NEW: RouteChronology
                    "to": path[index + 1],  # NEW: RouteChronology
                    "tx_hash": transaction.get("hash") or transaction.get("tx_hash"),  # NEW: RouteChronology
                    "block_time": timestamp.isoformat(),  # NEW: RouteChronology
                    "amount": transaction.get("weight"),  # NEW: RouteChronology
                    "asset": transaction.get("token", "ETH"),  # NEW: RouteChronology
                }  # NEW: RouteChronology
                for index, (timestamp, transaction) in enumerate(selected_transactions)  # NEW: RouteChronology
            ],  # NEW: RouteChronology
        }  # NEW: RouteChronology

    @staticmethod
    def _route_amount_matches(G, path):  # NEW: RouteAmountMatching
        """Find exact amount/asset matches across adjacent observed route edges."""  # NEW: RouteAmountMatching
        evidence = []  # NEW: RouteAmountMatching
        match_count = 0  # NEW: RouteAmountMatching
        incomplete = False  # NEW: RouteAmountMatching
        if len(path) < 3:  # NEW: RouteAmountMatching
            return {"status": "unknown", "count": 0, "evidence": []}  # NEW: RouteAmountMatching
        for index in range(len(path) - 2):  # NEW: RouteAmountMatching
            incoming_edge = G.edges.get((path[index], path[index + 1]), {})  # NEW: RouteAmountMatching
            outgoing_edge = G.edges.get((path[index + 1], path[index + 2]), {})  # NEW: RouteAmountMatching
            incoming_transactions = incoming_edge.get("transactions") or []  # NEW: RouteAmountMatching
            outgoing_transactions = outgoing_edge.get("transactions") or []  # NEW: RouteAmountMatching
            if not incoming_transactions or not outgoing_transactions:  # NEW: RouteAmountMatching
                incomplete = True  # NEW: RouteAmountMatching
                continue  # NEW: RouteAmountMatching
            outgoing_by_key = {}  # NEW: RouteAmountMatching
            for transaction in outgoing_transactions:  # NEW: RouteAmountMatching
                if not isinstance(transaction, dict):  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                tx_hash = transaction.get("hash") or transaction.get("tx_hash")  # NEW: RouteAmountMatching
                token = str(transaction.get("token") or "ETH").strip().upper()  # NEW: RouteAmountMatching
                contract = str(transaction.get("contract_address") or transaction.get("contractAddress") or "").strip().lower()  # NEW: RouteAmountMatching
                try:  # NEW: RouteAmountMatching
                    amount = Decimal(str(transaction.get("weight")))  # NEW: RouteAmountMatching
                    time_value = transaction.get("block_time")  # NEW: RouteAmountMatching
                    timestamp = pd.to_datetime(time_value, unit="s", utc=True, errors="coerce") if isinstance(time_value, (int, float)) else pd.to_datetime(time_value, utc=True, errors="coerce")  # NEW: RouteAmountMatching
                except (InvalidOperation, TypeError, ValueError):  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                if not tx_hash or pd.isna(timestamp) or not amount.is_finite():  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                if amount <= 0:  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                if token != "ETH" and not contract:  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                asset_key = ("native", "") if token == "ETH" and not contract else ("contract", contract)  # NEW: RouteAmountMatching
                key = (asset_key, amount)  # NEW: RouteAmountMatching
                outgoing_by_key.setdefault(key, []).append((timestamp, tx_hash, amount))  # NEW: RouteAmountMatching
            for candidates in outgoing_by_key.values():  # NEW: RouteAmountMatching
                candidates.sort(key=lambda item: item[0])  # NEW: RouteAmountMatching
            next_candidate = {}  # NEW: RouteAmountMatching
            incoming_valid = []  # NEW: RouteAmountMatching
            for transaction in incoming_transactions:  # NEW: RouteAmountMatching
                if not isinstance(transaction, dict):  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                tx_hash = transaction.get("hash") or transaction.get("tx_hash")  # NEW: RouteAmountMatching
                token = str(transaction.get("token") or "ETH").strip().upper()  # NEW: RouteAmountMatching
                contract = str(transaction.get("contract_address") or transaction.get("contractAddress") or "").strip().lower()  # NEW: RouteAmountMatching
                try:  # NEW: RouteAmountMatching
                    amount = Decimal(str(transaction.get("weight")))  # NEW: RouteAmountMatching
                    time_value = transaction.get("block_time")  # NEW: RouteAmountMatching
                    timestamp = pd.to_datetime(time_value, unit="s", utc=True, errors="coerce") if isinstance(time_value, (int, float)) else pd.to_datetime(time_value, utc=True, errors="coerce")  # NEW: RouteAmountMatching
                except (InvalidOperation, TypeError, ValueError):  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                if not tx_hash or pd.isna(timestamp) or not amount.is_finite():  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                if amount <= 0:  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                if token != "ETH" and not contract:  # NEW: RouteAmountMatching
                    incomplete = True  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                asset_key = ("native", "") if token == "ETH" and not contract else ("contract", contract)  # NEW: RouteAmountMatching
                incoming_valid.append((timestamp, tx_hash, token, contract, amount, asset_key))  # NEW: RouteAmountMatching
            for timestamp, tx_hash, token, contract, amount, asset_key in sorted(incoming_valid, key=lambda item: item[0]):  # NEW: RouteAmountMatching
                key = (asset_key, amount)  # NEW: RouteAmountMatching
                candidates = outgoing_by_key.get(key, [])  # NEW: RouteAmountMatching
                candidate_index = next_candidate.get(key, 0)  # NEW: RouteAmountMatching
                while candidate_index < len(candidates) and candidates[candidate_index][0] < timestamp:  # NEW: RouteAmountMatching
                    candidate_index += 1  # NEW: RouteAmountMatching
                if candidate_index >= len(candidates):  # NEW: RouteAmountMatching
                    next_candidate[key] = candidate_index  # NEW: RouteAmountMatching
                    continue  # NEW: RouteAmountMatching
                out_time, out_hash, _ = candidates[candidate_index]  # NEW: RouteAmountMatching
                next_candidate[key] = candidate_index + 1  # NEW: RouteAmountMatching
                match_count += 1  # NEW: RouteAmountMatching
                if len(evidence) < 10:  # NEW: RouteAmountMatching
                    evidence.append({  # NEW: RouteAmountMatching
                        "from": path[index],  # NEW: RouteAmountMatching
                        "via": path[index + 1],  # NEW: RouteAmountMatching
                        "to": path[index + 2],  # NEW: RouteAmountMatching
                        "in_tx_hash": tx_hash,  # NEW: RouteAmountMatching
                        "out_tx_hash": out_hash,  # NEW: RouteAmountMatching
                        "in_time": timestamp.isoformat(),  # NEW: RouteAmountMatching
                        "out_time": out_time.isoformat(),  # NEW: RouteAmountMatching
                        "elapsed_seconds": (out_time - timestamp).total_seconds(),  # NEW: RouteAmountMatching
                        "amount": str(amount),  # NEW: RouteAmountMatching
                        "asset": token,  # NEW: RouteAmountMatching
                        "contract_address": contract or None,  # NEW: RouteAmountMatching
                    })  # NEW: RouteAmountMatching
        status = "candidate_matches" if match_count else "unknown" if incomplete else "no_candidate_matches"  # NEW: RouteAmountMatching
        return {"status": status, "count": match_count, "evidence": evidence}  # NEW: RouteAmountMatching

    @staticmethod
    def _candidate_matching_graph(G):  # NEW: TraceCompleteness
        """Copy edge evidence so matching-only records cannot mutate the trace graph."""  # NEW: TraceCompleteness
        return copy.deepcopy(G)  # NEW: TraceCompleteness

    @staticmethod
    def _add_candidate_evidence_edges(G, edge_records):  # NEW: RouteAmountMatching
        """Add seed-only opposite-direction records to a matching-only graph."""  # NEW: RouteAmountMatching
        for edge in edge_records:  # NEW: RouteAmountMatching
            source = edge["from"].lower()  # NEW: RouteAmountMatching
            destination = edge["to"].lower()  # NEW: RouteAmountMatching
            record = edge["record"]  # NEW: RouteAmountMatching
            weight = edge["weight"]  # NEW: RouteAmountMatching
            if G.has_edge(source, destination):  # NEW: RouteAmountMatching
                G[source][destination]["weight"] += weight  # NEW: RouteAmountMatching
                G[source][destination]["tx_count"] += 1  # NEW: RouteAmountMatching
                G[source][destination].setdefault("transactions", []).append(record)  # NEW: RouteAmountMatching
            else:  # NEW: RouteAmountMatching
                G.add_edge(  # NEW: RouteAmountMatching
                    source, destination,  # NEW: RouteAmountMatching
                    weight=weight,  # NEW: RouteAmountMatching
                    tx_hash=record.get("hash", ""),  # NEW: RouteAmountMatching
                    block=record.get("block", 0),  # NEW: RouteAmountMatching
                    tx_count=1,  # NEW: RouteAmountMatching
                    transactions=[record],  # NEW: RouteAmountMatching
                    token=edge.get("token", record.get("token", "ETH")),  # NEW: RouteAmountMatching
                    contract_address=edge.get("contract_address"),  # NEW: RouteAmountMatching
                )  # NEW: RouteAmountMatching

    @classmethod
    def find_two_edge_amount_candidates(cls, G, max_paths=1000, max_candidates=100):  # NEW: RouteAmountMatching
        """Find matched amount/time evidence on directed two-edge paths, regardless of labels."""  # NEW: RouteAmountMatching
        candidates = []  # NEW: RouteAmountMatching
        paths_scanned = 0  # NEW: RouteAmountMatching
        candidate_paths_found = 0  # NEW: RouteAmountMatching
        unknown_paths_found = 0  # NEW: TraceCompleteness
        truncated = False  # NEW: RouteAmountMatching
        candidates_truncated = False  # NEW: RouteAmountMatching
        for middle in sorted(G.nodes(), key=str):  # NEW: RouteAmountMatching
            predecessors = sorted(G.predecessors(middle), key=str)  # NEW: RouteAmountMatching
            successors = sorted(G.successors(middle), key=str)  # NEW: RouteAmountMatching
            for source in predecessors:  # NEW: RouteAmountMatching
                for destination in successors:  # NEW: RouteAmountMatching
                    if source == destination:  # NEW: RouteAmountMatching
                        continue  # NEW: RouteAmountMatching
                    if paths_scanned >= max_paths:  # NEW: RouteAmountMatching
                        truncated = True  # NEW: RouteAmountMatching
                        break  # NEW: RouteAmountMatching
                    paths_scanned += 1  # NEW: RouteAmountMatching
                    path = [source, middle, destination]  # NEW: RouteAmountMatching
                    matches = cls._route_amount_matches(G, path)  # NEW: RouteAmountMatching
                    if matches["count"] == 0:  # NEW: RouteAmountMatching
                        if matches["status"] == "unknown":  # NEW: TraceCompleteness
                            unknown_paths_found += 1  # NEW: TraceCompleteness
                        continue  # NEW: RouteAmountMatching
                    candidate_paths_found += 1  # NEW: RouteAmountMatching
                    if len(candidates) < max_candidates:  # NEW: RouteAmountMatching
                        candidates.append({  # NEW: RouteAmountMatching
                            "path": path,  # NEW: RouteAmountMatching
                            "source": source,  # NEW: RouteAmountMatching
                            "via": middle,  # NEW: RouteAmountMatching
                            "destination": destination,  # NEW: RouteAmountMatching
                            "source_label": G.nodes[source].get("label") or None,  # NEW: RouteAmountMatching
                            "via_label": G.nodes[middle].get("label") or None,  # NEW: RouteAmountMatching
                            "destination_label": G.nodes[destination].get("label") or None,  # NEW: RouteAmountMatching
                            "amount_match_status": matches["status"],  # NEW: RouteAmountMatching
                            "amount_match_count": matches["count"],  # NEW: RouteAmountMatching
                            "amount_match_evidence": matches["evidence"],  # NEW: RouteAmountMatching
                            "fund_continuity": "unverified",  # NEW: RouteAmountMatching
                            "interpretation": "Exact asset/amount matches with ordered timestamps are candidate evidence only; they do not prove fund continuity.",  # NEW: RouteAmountMatching
                        })  # NEW: RouteAmountMatching
                    else:  # NEW: RouteAmountMatching
                        candidates_truncated = True  # NEW: RouteAmountMatching
                if truncated:  # NEW: RouteAmountMatching
                    break  # NEW: RouteAmountMatching
            if truncated:  # NEW: RouteAmountMatching
                break  # NEW: RouteAmountMatching
        return {  # NEW: RouteAmountMatching
            "candidates": candidates,  # NEW: RouteAmountMatching
            "candidate_paths_found": candidate_paths_found,  # NEW: RouteAmountMatching
            "unknown_paths_found": unknown_paths_found,  # NEW: TraceCompleteness
            "paths_scanned": paths_scanned,  # NEW: RouteAmountMatching
            "truncated": truncated,  # NEW: RouteAmountMatching
            "candidates_truncated": candidates_truncated,  # NEW: RouteAmountMatching
            "max_paths": max_paths,  # NEW: RouteAmountMatching
            "max_candidates": max_candidates,  # NEW: RouteAmountMatching
        }  # NEW: RouteAmountMatching

    def find_paths_to_exchanges(self, G, seed, cutoff=6):
        exchange_nodes = [n for n in G.nodes() if G.nodes[n].get("is_cex")]
        all_paths      = []

        for exchange in exchange_nodes:
            try:
                for path in nx.all_simple_paths(G, seed.lower(), exchange, cutoff=cutoff):
                    total_eth = sum(
                        self._native_edge_weight(G, path[i], path[i+1])  # NEW: Feature3(USD trace)
                        for i in range(len(path) - 1)
                    )
                    chronology = self._route_chronology(G, path)  # NEW: RouteChronology
                    amount_matches = self._route_amount_matches(G, path)  # NEW: RouteAmountMatching
                    all_paths.append({
                        "destination":       exchange,
                        "destination_label": G.nodes[exchange].get("label", exchange),
                        "hops":              len(path) - 1,
                        "path":              path,
                        "total_eth":         total_eth,
                        "gross_edge_eth":    total_eth,  # NEW: RouteEvidenceSemantics
                        "amount_basis":      "gross_sum_of_native_transfer_amounts_across_edges",  # NEW: RouteEvidenceSemantics
                        "fund_continuity":   "unverified",  # NEW: RouteEvidenceSemantics
                        "interpretation":    "Directed address path; does not prove the same funds moved through every hop.",  # NEW: RouteEvidenceSemantics
                        "chronology_status": chronology["status"],  # NEW: RouteChronology
                        "chronology_start":  chronology["start"],  # NEW: RouteChronology
                        "chronology_end":    chronology["end"],  # NEW: RouteChronology
                        "chronology_evidence": chronology["evidence"],  # NEW: RouteChronology
                        "amount_match_status": amount_matches["status"],  # NEW: RouteAmountMatching
                        "amount_match_count": amount_matches["count"],  # NEW: RouteAmountMatching
                        "amount_match_evidence": amount_matches["evidence"],  # NEW: RouteAmountMatching
                        "amount_match_interpretation": "Exact asset/amount matches across adjacent edges are candidate evidence only; they do not prove fund continuity.",  # NEW: RouteAmountMatching
                    })
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue

        return sorted(all_paths, key=lambda x: x["hops"])

    # ── SHARED FUNDER ANALYSIS ───────────────────────────────────

    def find_shared_funders(self, addresses, min_eth=0.001, sleep_between=0.3):
        from collections import defaultdict
        funder_map = defaultdict(set)

        for addr in addresses:
            addr = addr.lower()
            print(f"  Fetching inflows for {addr[:12]}...")
            time.sleep(sleep_between)

            raw = self.etherscan.get_normal_transactions(addr)
            if not raw:
                continue

            df      = self.normalizer.normal_txs(raw, addr)
            inflows = df[
                (df["direction"] == "in") &
                (df["value_eth"] >= min_eth)
            ]
            for _, tx in inflows.iterrows():
                funder_map[tx["from"]].add(addr)

        shared = [
            {
                "funder":           funder,
                "funder_label":     self.enricher.lookup(funder).get("label"),
                "funded_count":     len(funded),
                "funded_addresses": list(funded),
            }
            for funder, funded in funder_map.items()
            if len(funded) >= 2
        ]

        if not shared:
            return pd.DataFrame()

        return (
            pd.DataFrame(shared)
            .sort_values("funded_count", ascending=False)
            .reset_index(drop=True)
        )

    # ── SIGNAL TOKEN FILTER ──────────────────────────────────────

    # Minimum outbound volume to appear in the clean token summary.
    # Tokens below this threshold are almost certainly spam airdrops.
    TOKEN_MIN_OUT_VOLUME = 100.0

    # Well-known legitimate token symbols — always included regardless
    # of volume, so small but meaningful flows are never suppressed.
    TOKEN_WHITELIST = {
        "eth", "weth", "usdt", "usdc", "dai", "busd", "tusd", "fdusd",
        "usdd", "frax", "gusd", "usdp", "lusd", "wbtc", "btc", "bnb",
        "matic", "arb", "op", "avax", "ftm", "link", "uni", "aave",
        "crv", "snx", "mkr", "comp", "bal", "1inch", "knc", "rndr",
        "sand", "mana", "axs", "grt", "ldo", "rpl", "steth", "reth",
        "cbeth", "nexo", "repv2", "pol",
    }

    # Maximum credible token volume. Transfers above this are uint256
    # integer overflow artifacts from malicious contracts — not real value.
    # 1 trillion (10^12) is a safe ceiling: even SHIB's total supply is
    # ~589 trillion but individual wallet transfers this large are not
    # investigatively meaningful. Adjust down to 10^9 for stricter filtering.
    TOKEN_MAX_VOLUME = 1_000_000_000_000  # 10^12

    @staticmethod
    def _is_signal_token(sym: str, out_vol: float, in_vol: float) -> bool:
        """
        Return True if a token should appear in the clean summary.

        Filters out:
        - Non-ASCII symbols (homoglyph spoofs)
        - URL-based token names (phishing airdrop lures)
        - Tokens with zero outbound AND low inbound volume (pure spam)
        - Memecoins / named tokens below the minimum volume threshold
        - uint256 overflow artifacts (volumes above TOKEN_MAX_VOLUME)
        """
        if not isinstance(sym, str) or not sym:
            return False

        # Non-ASCII → homoglyph spoof
        if not sym.isascii():
            return False

        sym_lower = sym.lower()

        # URL in name → phishing lure
        url_indicators = ("http", "www.", ".com", ".org", ".net",
                          ".io", ".pro", ".site", ".tech", ".cash",
                          "visit ", "claim ", "earn ", "reward")
        if any(u in sym_lower for u in url_indicators):
            return False

        # uint256 overflow artifact — volume is mathematically impossible
        # for any legitimate token transfer at this scale
        if out_vol > MultiHopTracer.TOKEN_MAX_VOLUME or \
           in_vol  > MultiHopTracer.TOKEN_MAX_VOLUME:
            return False

        # Whitelist — always show, even at low volume
        if sym_lower in MultiHopTracer.TOKEN_WHITELIST:
            return True

        # For everything else: require meaningful outbound volume
        # Inbound-only spam airdrops have out_vol == 0
        return out_vol >= MultiHopTracer.TOKEN_MIN_OUT_VOLUME

    # ── SUMMARY BUILDER ──────────────────────────────────────────

    def _build_summary(
        self,
        seed,
        hops_df,
        G,
        token_df: pd.DataFrame = None,
        token_positions: list[dict] | None = None,
    ) -> dict:
        if hops_df.empty:
            return {}

        token_summary = {}
        token_summary_clean = {}
        positions = token_positions or []
        for position in positions:
            key = (
                f"{position['chain']}:{position['wallet_address']}:"
                f"{position['contract_address']}"
            )
            entry = {
                **position,
                "volume_out": float(Decimal(position["outgoing_units"] or "0")),
                "volume_in": float(Decimal(position["incoming_units"] or "0")),
                "tx_count": position["transfer_count"],
            }
            token_summary[key] = entry
            if position.get("candidate_status") == "value_candidate":
                token_summary_clean[key] = entry

        spoof_addresses = (
            hops_df[hops_df["spoof_tokens"].apply(lambda x: len(x) > 0)]["address"].tolist()
            if "spoof_tokens" in hops_df.columns else []
        )

        return {
            "total_addresses_traced": len(hops_df),
            "total_edges":            G.number_of_edges(),
            "max_depth_reached":      int(hops_df["depth"].max()),
            "exchange_endpoints":     sum(1 for n in G.nodes() if G.nodes[n].get("is_cex")),
            "mixer_endpoints":        sum(1 for n in G.nodes() if G.nodes[n].get("is_mixer")),
            "halted_nodes":           int(hops_df["expansion_halted"].sum()),
            "wallet_nodes":           int((hops_df["classification"] == "wallet").sum()),
            "high_volume_halted":     int(
                (hops_df["classification"] == "high_volume_infrastructure").sum()
            ),
            "total_eth_traced":       sum(  # NEW: Feature3(USD trace)
                self._native_edge_weight(G, u, v) for u, v in G.edges()),  # NEW: Feature3(USD trace)
            "token_symbols_seen":     [
                f"{entry.get('token_symbol') or 'Unknown'} "
                f"({entry.get('contract_address')})"
                for entry in token_summary_clean.values()
            ],
            "token_summary":          token_summary_clean,
            "token_summary_all":      token_summary,
            "spoof_token_addresses":  spoof_addresses,
            "token_metadata_review_addresses": spoof_addresses,
            "token_positions": positions,
        }

    # ── REPORT PRINTER ───────────────────────────────────────────

    def print_trace(self, result: dict):
        seed       = result["seed"]
        hops_df    = result["hops"]
        G          = result["graph"]
        summary    = result["summary"]
        token      = self.chain_cfg["native_token"]
        bridge_df  = result.get("bridge_events", pd.DataFrame())
        token_df   = result.get("token_flows",   pd.DataFrame())
        peel_chains = result.get("peel_chain_evidence", [])
        peel_cycles_excluded = result.get("peel_chain_cycles_excluded", 0)

        print(f"\n{'═'*60}")
        print(f"  TRACE REPORT")
        print(f"  Seed      : {seed}")
        print(f"  Chain     : {self.chain.upper()} ({token})")
        print(f"  Direction : {result['direction']}")
        print(f"  Generated : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
        print(f"{'═'*60}")

        print(f"\n  Addresses traced    : {summary.get('total_addresses_traced', 0)}")
        print(f"  Graph edges         : {summary.get('total_edges', 0)}")
        print(f"  Max depth           : {summary.get('max_depth_reached', 0)}")
        print(f"  Exchange endpoints  : {summary.get('exchange_endpoints', 0)}")
        print(f"  Mixer endpoints     : {summary.get('mixer_endpoints', 0)}")
        print(f"  High-volume halted  : {summary.get('high_volume_halted', 0)}")
        # NEW: Feature4 + Feature2 — add clustering and sanctions summary
        if not hops_df.empty:
            clustered = hops_df["cluster_id"].notna().sum()
            if clustered > 0:
                num_clusters = int(hops_df[hops_df["cluster_id"].notna()]["cluster_id"].nunique())
                print(f"  Clusters found      : {num_clusters} ({int(clustered)} addresses)")
            sanctioned_hits = hops_df["sanctioned_hit"].sum()
            if sanctioned_hits > 0:
                print(f"  🚨 SANCTIONS HITS   : {int(sanctioned_hits)}")
        print(f"  Bridge events found : {len(bridge_df)}")
        # Show top signal tokens by outbound volume instead of raw symbol list
        token_summary_clean = summary.get("token_summary", {})
        if token_summary_clean:
            top_tokens = sorted(token_summary_clean.items(),
                                key=lambda x: x[1]["volume_out"], reverse=True)[:6]
            top_str    = ", ".join(sym for sym, _ in top_tokens)
            total_clean = len(token_summary_clean)
            total_all   = len(summary.get("token_summary_all", {}))
            print(f"  Token types seen    : {total_clean} signal "
                  f"({total_all - total_clean} suppressed) — top: {top_str}")
        else:
            print(f"  Token types seen    : none")
        metadata_review_addresses = summary.get(
            "token_metadata_review_addresses",
            summary.get("spoof_token_addresses", []),
        )
        if metadata_review_addresses:
            print(
                f"  ⚠️  Token metadata review at: "
                f"{len(metadata_review_addresses)} address(es)"
            )
            print("  Metadata caveat     : flags are heuristic and do not establish token authenticity, victim impact, or sender intent.")  # NEW: TokenMetadataCaveat
        print(f"  Total {token} traced    : {summary.get('total_eth_traced', 0.0):.5f}")
        fetch_status = result.get("fetch_completeness", {})  # NEW: TraceCompleteness
        if fetch_status:  # NEW: TraceCompleteness
            print(f"  Transaction fetches : {fetch_status.get('fetches', 0)} attempted; "  # NEW: TraceCompleteness
                  f"{fetch_status.get('local_limit_hits', 0)} local limit(s) reached")  # NEW: TraceCompleteness
            print("  Coverage caveat     : provider-level completeness is not verified.")  # NEW: TraceCompleteness
            limited_fetches = [  # NEW: TraceCompleteness
                item for item in fetch_status.get("by_address_and_type", [])  # NEW: TraceCompleteness
                if item.get("local_limit_reached")  # NEW: TraceCompleteness
            ]  # NEW: TraceCompleteness
            for item in limited_fetches[:5]:  # NEW: TraceCompleteness
                if item.get("local_limit_reached"):  # NEW: TraceCompleteness
                    print(  # NEW: TraceCompleteness
                        f"    Possible truncation: {item['address'][:10]}... "  # NEW: TraceCompleteness
                        f"depth {item['depth']} {item['transaction_type']} "  # NEW: TraceCompleteness
                        f"returned {item['records_returned']:,} of local limit "  # NEW: TraceCompleteness
                        f"{item['local_record_limit']:,}"  # NEW: TraceCompleteness
                    )  # NEW: TraceCompleteness
            if len(limited_fetches) > 5:  # NEW: TraceCompleteness
                print(f"    ... and {len(limited_fetches) - 5} more capped fetch(es).")  # NEW: TraceCompleteness
        if peel_cycles_excluded:
            print(f"  Peel-chain cycles excluded: {peel_cycles_excluded} node(s) for cycle-safe detection.")

        # NEW: PeelChainEvidence — these are topology candidates, not intent findings.
        if peel_chains:
            print(f"\n{'─'*60}")
            print(f"  PEEL-CHAIN TOPOLOGY CANDIDATES ({len(peel_chains)})")
            print(f"{'─'*60}")
            print("  Linear flow topology is not proof of peel intent or continuous fund identity.")
            for index, assessment in enumerate(peel_chains[:5], start=1):
                print(f"\n  Candidate {index}: {' → '.join(a[:10] for a in assessment['chain'])}")
                print(f"    Forwarder activity: {assessment['activity_status']}")
                print(f"    Transaction hashes: {assessment['transaction_evidence_status']}")
                if assessment.get("cycle_nodes_excluded"):
                    print("    Note: adjacent cyclic topology was excluded from this candidate assessment.")
                for edge in assessment["edges"]:
                    txs = edge["transactions"]
                    print(
                        f"    {edge['from'][:10]} → {edge['to'][:10]} "
                        f"({len(txs)} observed transaction record(s))"
                    )
                    for transaction in txs[:3]:
                        amount = transaction["amount"]
                        amount_text = amount if amount is not None else "amount unavailable"
                        asset = transaction["asset"] or "asset unavailable"
                        tx_hash = transaction["tx_hash"] or "hash unavailable"
                        print(
                            f"      {amount_text} {asset} at "
                            f"{transaction['block_time'] or 'time unavailable'} "
                            f"(tx {tx_hash})"
                        )
                    if len(txs) > 3:
                        print(f"      … {len(txs) - 3} additional transaction record(s) omitted")
                if assessment["activity_status"] == "above_threshold":
                    print("    Note: at least one intermediate exceeds the detector's low-activity threshold.")

        print(f"\n{'─'*60}")
        print(f"  HOP-BY-HOP BREAKDOWN")
        print(f"{'─'*60}")

        for depth in sorted(hops_df["depth"].unique()):
            depth_nodes = hops_df[hops_df["depth"] == depth]
            print(f"\n  ── Depth {depth} ({len(depth_nodes)} nodes) ──")

            for _, hop in depth_nodes.iterrows():
                status = "🔴 HALTED" if hop["expansion_halted"] else "🔵 TRACED"
                label  = f" [{hop['label']}]" if hop.get("label") else ""
                print(f"\n    {status}  {hop['address']}{label}")
                print(f"    Classification : {hop['classification']}")
                print(f"    Transactions   : {int(hop['tx_count'])}")
                print(f"    {token} In         : {hop['eth_in']:.5f}")
                print(f"    {token} Out        : {hop['eth_out']:.5f}")
                print(f"    Retained       : {hop['retention_eth']:.5f}")
                if hop["expansion_halted"]:
                    print(f"    Halt reason    : {hop['halt_reason']}")

                # NEW: Feature4 — Show cluster membership if any
                if pd.notna(hop.get("cluster_id")):
                    print(f"    Cluster ID     : {int(hop['cluster_id'])}")

                # NEW: Feature2 — Show sanctions screening results
                if hop.get("sanctioned_hit", False):
                    entity = hop.get("sanctioned_entity", "Unknown")
                    print(f"    🚨 SANCTIONS HIT: {entity}")
                elif pd.notna(hop.get("sanctions_proximity")) and hop["sanctions_proximity"] >= 0:
                    proximity = int(hop["sanctions_proximity"])
                    if proximity == 0:
                        print(f"    ⚠️  Direct OFAC SDN match")
                    else:
                        print(f"    ⚠️  {proximity} hop(s) from sanctioned address")

                # Show spoof tokens detected at this hop
                spoofs = hop.get("spoof_tokens", [])
                if spoofs:
                    print(f"    ⚠️  TOKEN METADATA REVIEW FLAGS ({len(spoofs)}):")
                    for s in spoofs:
                        if isinstance(s, dict):
                            print(f"       {s['icon']} '{s['symbol']}' "
                                  f"({s.get('contract_address', 'contract unavailable')}) "
                                  f"[{s.get('metadata_risk', 'metadata heuristic')}]  "
                                  f"sent={s['sent_count']} ({s['sent_vol']:,.2f})  "
                                  f"recv={s['recv_count']} ({s['recv_vol']:,.2f})")
                            print(f"          → {s['role']}")
                        else:
                            print(f"       ⚠️  {s}")

                # Show price-qualified token candidates at this hop.
                if not token_df.empty and "hop_address" in token_df.columns:
                    hop_tokens = token_df[token_df["hop_address"] == hop["address"]]
                    if not hop_tokens.empty:
                        candidate_tokens = hop_tokens[hop_tokens["is_candidate"]]
                        for contract, grp in candidate_tokens.groupby("contractAddress"):
                            out_v = grp[grp["direction"] == "out"]["value_norm"].sum()
                            in_v  = grp[grp["direction"] == "in"]["value_norm"].sum()
                            symbol = grp["tokenSymbol"].iloc[0]
                            status = grp["price_status"].iloc[0]
                            print(
                                f"    🪙 {symbol} ({contract}) in={in_v:,.6f} "
                                f"out={out_v:,.6f} price={status}"
                            )

        # ── Token flow summary — signal tokens only ───────────────
        token_summary     = summary.get("token_summary", {})
        token_summary_all = summary.get("token_summary_all", {})
        suppressed        = len(token_summary_all) - len(token_summary)

        if token_summary:
            print(f"\n{'─'*60}")
            print(f"  TOKEN FLOW SUMMARY  (signal tokens only)")
            if suppressed > 0:
                print(f"  {suppressed} spam/airdrop/URL tokens suppressed — "
                      f"all tokens saved to token_flows CSV")
            print(f"{'─'*60}")
            print(f"  {'Token / contract':<54} {'Vol Out':>15} {'Vol In':>15} {'Txs':>6}")
            for key, stats in sorted(
                token_summary.items(),
                key=lambda item: item[1]["volume_out"],
                reverse=True,
            ):
                identity = (
                    f"{stats.get('token_symbol') or 'Unknown'} "
                    f"{stats.get('contract_address')}"
                )
                print(
                    f"  {identity[:54]:<54} "
                    f"{stats['volume_out']:>15,.6f} "
                    f"{stats['volume_in']:>15,.6f} {stats['tx_count']:>6}"
                )

        query_counts = result.get("token_balance_queries", {})
        triage_status = result.get("token_triage_status", "unavailable")
        triage_positions = result.get("token_positions", [])
        print(f"\n  ERC-20 triage: {triage_status}")
        if triage_status == "available":
            print(
                f"  {len(token_df)} transfer events · "
                f"{len(triage_positions)} chain/wallet/contract positions"
            )
            print(
                "  Net units are transfer-derived over the fetched range, not an "
                "authoritative balance; USD estimates use current contract prices."
            )
        if query_counts:
            print(
                "\n  Token balance checks: "
                f"{query_counts.get('queried', 0)} queried, "
                f"{query_counts.get('cached', 0)} cached, "
                f"{query_counts.get('deferred', 0)} deferred by per-trace budget, "
                f"{query_counts.get('deferred_daily_budget', 0)} deferred by daily budget, "
                f"{query_counts.get('failed', 0)} failed, "
                f"{query_counts.get('unsupported_chain', 0)} unsupported chain, "
                f"{query_counts.get('skipped', 0)} not eligible"
            )
        for position in triage_positions:
            net_units = position.get("net_units")
            net_raw = position.get("net_raw")
            gross_units = position.get("gross_flow_units")
            gross_usd = position.get("gross_flow_usd")
            net_usd = position.get("net_position_usd_estimate")
            price_usd = position.get("price_usd")
            balance_value = (
                f"{position.get('balance_units')} units "
                f"({position.get('balance_raw')} raw)"
                if position.get("balance_status") == "available"
                else position.get("balance_error") or "no confirmed balance"
            )
            print(
                f"    {position.get('chain')} {position.get('wallet_address')} | "
                f"{position.get('token_symbol') or 'Unknown'} "
                f"{position.get('contract_address')}"
            )
            print(
                f"      transfers={position.get('transfer_count', 0)} "
                f"net={net_units if net_units is not None else 'unavailable'} "
                f"(raw={net_raw if net_raw is not None else 'unavailable'}) | "
                f"gross={gross_units if gross_units is not None else 'unavailable'} "
                f"(estimate_usd={gross_usd if gross_usd is not None else 'unavailable'}) "
                f"net_estimate_usd={net_usd if net_usd is not None else 'unavailable'}"
            )
            print(
                f"      price={position.get('price_status')} "
                f"value_usd={price_usd if price_usd is not None else 'unavailable'} "
                f"source={position.get('price_source') or 'unavailable'} "
                f"retrieved={position.get('price_retrieved_at') or 'unavailable'}"
            )
            print(
                f"      candidate={position.get('candidate_status')} "
                f"reasons={','.join(position.get('candidate_reasons') or [])} "
                f"metadata_review={position.get('metadata_risk') or 'none'}"
            )
            print(
                f"      balance_query={position.get('balance_query_status')} "
                f"balance={balance_value} "
                f"tag={position.get('balance_snapshot_tag') or 'not queried'} "
                f"retrieved={position.get('balance_retrieved_at') or 'unavailable'}"
            )
            print(
                f"      counterparties="
                f"{','.join(position.get('counterparties') or []) or 'none observed'} "
                f"notable={','.join(position.get('notable_counterparties') or []) or 'none'}"
            )
        if triage_status == "available" and triage_positions:
            print(
                "  Token balance queries read the latest available state; "
                "they are not pinned to the history end block."
            )

        # ── Cross-chain bridge section ────────────────────────────
        if not bridge_df.empty:
            print(f"\n{'─'*60}")
            print(f"  CROSS-CHAIN BRIDGE ACTIVITY")
            print(f"{'─'*60}")
            self.bridge_detector.print_report(bridge_df, token=token)

        # ── Paths to exchanges ────────────────────────────────────
        paths = result.get("exchange_paths") or self.find_paths_to_exchanges(G, seed)
        if paths:
            print(f"\n{'─'*60}")
            print(f"  PATHS TO EXCHANGES")
            print(f"{'─'*60}")
            for p in paths[:5]:
                print(f"\n  → {p['destination_label']}  "
                      f"({p['hops']} hops, {p['total_eth']:.5f} {token})")
                print(f"    Path: {' → '.join([a[:10] for a in p['path']])}")
            # NEW: RouteEvidenceSemantics — sums can count related funds at multiple hops.
            print("    Amount is gross transfer volume across route edges, not funds proven to reach the exchange.")
            # NEW: RouteChronology — chronology is supporting evidence, not proof of fund continuity.
            print(f"    Chronology: {p['chronology_status']} (timestamps cannot prove fund continuity).")
            if p["amount_match_count"]:  # NEW: RouteAmountMatching
                print(f"    Exact asset/amount candidates across adjacent edges: {p['amount_match_count']} (not proof of fund continuity).")  # NEW: RouteAmountMatching
                for match in p["amount_match_evidence"][:3]:  # NEW: RouteAmountMatching
                    print(  # NEW: RouteAmountMatching
                        f"      {match['from'][:10]} → {match['via'][:10]} → {match['to'][:10]}: "  # NEW: RouteAmountMatching
                        f"{match['amount']} {match['asset']} · "  # NEW: RouteAmountMatching
                        f"+{match['elapsed_seconds']:.1f}s · "  # NEW: RouteAmountMatching
                        f"{match['in_time']} → {match['out_time']} · "  # NEW: RouteAmountMatching
                        f"{match['in_tx_hash'] or 'unavailable'} → {match['out_tx_hash'] or 'unavailable'}"  # NEW: RouteAmountMatching
                    )  # NEW: RouteAmountMatching
            if p["chronology_evidence"]:
                for item in p["chronology_evidence"]:
                    print(
                        f"      {item['from'][:10]} → {item['to'][:10]}: "
                        f"{item['block_time']} · "
                        f"{item['amount'] if item['amount'] is not None else 'amount unavailable'} "
                        f"{item['asset']} (tx {item['tx_hash'] or 'unavailable'})"
                    )

        pass_through = result.get("two_edge_amount_candidates", {})  # NEW: RouteAmountMatching
        candidate_paths = pass_through.get("candidates", [])  # NEW: RouteAmountMatching
        if pass_through.get("paths_scanned", 0):  # NEW: RouteAmountMatching
            print(f"\n{'─'*60}")  # NEW: RouteAmountMatching
            print("  TWO-EDGE PASS-THROUGH CANDIDATES")  # NEW: RouteAmountMatching
            print(f"{'─'*60}")  # NEW: RouteAmountMatching
            print(f"  Evidence scope: {result.get('candidate_evidence_scope', 'trace_direction_only')}")  # NEW: RouteAmountMatching
            if fetch_status.get("potentially_incomplete"):  # NEW: TraceCompleteness
                print("  Warning: requested block range or local record caps mean candidate results may be incomplete.")  # NEW: TracePagePagination
            if pass_through.get("unknown_paths_found"):  # NEW: TraceCompleteness
                print(  # NEW: TraceCompleteness
                    f"  {pass_through['unknown_paths_found']} path(s) had missing transaction evidence; "  # NEW: TraceCompleteness
                    "they cannot be counted as matches or non-matches."  # NEW: TraceCompleteness
                )  # NEW: TraceCompleteness
            print(
                f"  {pass_through.get('candidate_paths_found', len(candidate_paths))} "  # NEW: RouteAmountMatching
                f"candidate path(s) from "  # NEW: RouteAmountMatching
                f"{pass_through['paths_scanned']} two-edge path(s) checked"  # NEW: RouteAmountMatching
            )  # NEW: RouteAmountMatching
            if pass_through.get("truncated"):  # NEW: RouteAmountMatching
                print(
                    f"  Candidate scan capped at {pass_through['max_paths']} paths; "
                    "results may be incomplete."  # NEW: RouteAmountMatching
                )  # NEW: RouteAmountMatching
            if pass_through.get("candidates_truncated"):  # NEW: RouteAmountMatching
                print(
                    f"  Candidate display capped at {pass_through['max_candidates']} "
                    "paths; not all findings are listed."  # NEW: RouteAmountMatching
                )  # NEW: RouteAmountMatching
            if not candidate_paths:  # NEW: RouteAmountMatching
                print("  No candidates observed in the scanned paths; this does not establish absence of matching flows.")  # NEW: TraceCompleteness
            for candidate in candidate_paths[:10]:  # NEW: RouteAmountMatching
                print(
                    f"\n  {candidate['source'][:10]} → {candidate['via'][:10]} "
                    f"→ {candidate['destination'][:10]}: "  # NEW: RouteAmountMatching
                    f"{candidate['amount_match_count']} exact amount/time match(es)"  # NEW: RouteAmountMatching
                )  # NEW: RouteAmountMatching
                for match in candidate["amount_match_evidence"][:2]:  # NEW: RouteAmountMatching
                    print(
                        f"    {match['amount']} {match['asset']} · "
                        f"+{match['elapsed_seconds']:.1f}s · "  # NEW: RouteAmountMatching
                        f"{match['in_tx_hash']} → {match['out_tx_hash']}"  # NEW: RouteAmountMatching
                    )  # NEW: RouteAmountMatching
            print(
                "  Candidate evidence only; it does not establish that the "
                "same funds moved through the intermediate address."  # NEW: RouteAmountMatching
            )  # NEW: RouteAmountMatching
            print("  Provider-level result completeness is not verified; negative findings are not conclusive.")  # NEW: TraceCompleteness

        print(f"\n{'═'*60}\n")


    # ── STAGE 2: SAME-ADDRESS BRIDGE HANDOFF ────────────────────

    def chain_handoff(
        self,
        bridge_df:      pd.DataFrame,
        max_depth:      int   = 2,
        min_eth:        float = 0.001,
        trace_tokens:   bool  = True,
        min_token_usd:  float = 100.0,
        sleep_between:  float = 0.3,
    ) -> dict:
        """
        Stage 2 bridge continuation for same_address bridges.

        For each bridge event in bridge_df where match_method == "same_address",
        instantiate a new MultiHopTracer on the destination chain and continue
        the BFS from the same wallet address.

        Canonical bridges supported: Arbitrum, Optimism, Base, Polygon, zkSync.

        Parameters
        ----------
        bridge_df      : output of BridgeDetector.detect() or trace() bridge_events
        max_depth      : BFS depth on destination chain (default 2 — keep it tight)
        min_eth        : minimum native token value to follow
        trace_tokens   : whether to follow ERC-20 flows on destination chain
        min_token_usd  : minimum token value to follow
        sleep_between  : seconds between API calls

        Returns
        -------
        dict keyed by "chain:address" → trace result dict from destination chain
        """
        if bridge_df.empty:
            print("  [chain_handoff] No bridge events to process.")
            return {}

        same_addr_events = bridge_df[
            bridge_df["match_method"] == "same_address"
        ]

        if same_addr_events.empty:
            print("  [chain_handoff] No same_address bridge events — Stage 3 will handle amount_timing events.")  # NEW: Feature5

        # ── Pre-flight: check which destination chains have RPC configured ──
        # Do this before any API calls so the user knows upfront what will
        # work and what needs .env setup, rather than failing mid-run.
        dest_chains    = same_addr_events["destination_chain"].unique()
        missing_config = []
        for chain in dest_chains:
            if chain == "zksync":
                continue
            if chain not in CHAIN_CONFIG:
                continue
            rpc_var = CHAIN_CONFIG[chain]["rpc_env_var"]
            if not os.getenv(rpc_var):
                missing_config.append((chain, rpc_var))

        if missing_config:
            print(f"\n  [chain_handoff] ⚠️  Missing .env configuration for destination chains:")
            for chain, var in missing_config:
                print(f"     {chain.upper():12s} → add {var} to your .env file")
                explorer = CHAIN_CONFIG[chain]["explorer_name"]
                print(f"                    Get RPC URL from Alchemy/Infura, "
                      f"explorer: {explorer}")
            print()
            # Continue — chains with config will still run, missing ones skip gracefully

        results = {}

        for _, ev in same_addr_events.iterrows():
            dest_chain  = ev["destination_chain"]
            wallet_addr = ev["wallet"]
            bridge_name = ev["bridge_name"]
            amount      = ev["amount_eth"]

            # zkSync uses a different API endpoint family — skip for now
            if dest_chain == "zksync":
                print(f"  [chain_handoff] zkSync not yet supported (requires zkSync Era API).")
                print(f"                  Manually trace {wallet_addr} on zkSync Era explorer.")
                continue

            if dest_chain not in CHAIN_CONFIG:
                print(f"  [chain_handoff] Unknown destination chain '{dest_chain}' — skipping.")
                continue

            # Skip chains with missing RPC config rather than crashing
            rpc_var = CHAIN_CONFIG[dest_chain]["rpc_env_var"]
            if not os.getenv(rpc_var):
                print(f"  [chain_handoff] ⏭  Skipping {dest_chain.upper()} — "
                      f"{rpc_var} not set in .env")
                continue

            key = f"{dest_chain}:{wallet_addr}"
            if key in results:
                continue  # already traced this address on this chain

            print(f"\n{'─'*60}")
            print(f"  [chain_handoff] {bridge_name}")
            print(f"  Source chain  : {self.chain.upper()}")
            print(f"  Dest chain    : {dest_chain.upper()}")
            print(f"  Wallet        : {wallet_addr}")
            print(f"  Amount        : {amount:.5f} {self.chain_cfg['native_token']}")
            print(f"{'─'*60}")

            try:
                dest_tracer = MultiHopTracer(chain=dest_chain)
                result      = dest_tracer.trace(
                    seed_address  = wallet_addr,
                    max_depth     = max_depth,
                    min_eth       = min_eth,
                    direction     = "forward",
                    trace_tokens  = trace_tokens,
                    min_token_usd = min_token_usd,
                    sleep_between = sleep_between,
                )
                results[key] = result
                print(f"  [chain_handoff] ✅ Trace complete on {dest_chain.upper()}: "
                      f"{len(result['hops'])} hops found.")

            except Exception as e:
                print(f"  [chain_handoff] ⚠️  Failed on {dest_chain.upper()}: {e}")
                results[key] = {"error": str(e), "chain": dest_chain, "wallet": wallet_addr}

        # ── Stage 3: amount+timing bridge correlation ────────────────  # NEW: Feature5
        # For third-party bridges (Stargate, LiFi, Hop, Across, etc.)   # NEW: Feature5
        # the wallet address differs on the destination chain so same-   # NEW: Feature5
        # address tracing doesn't work.  We match by amount ± 15% and   # NEW: Feature5
        # a ±4h timestamp window on the destination chain's inbound txs. # NEW: Feature5
        at_events = bridge_df[bridge_df["match_method"] == "amount_timing"]  # NEW: Feature5
        if not at_events.empty:  # NEW: Feature5
            print(f"\n  [chain_handoff] Stage 3: correlating {len(at_events)} "  # NEW: Feature5
                  f"amount_timing event(s) on destination chains...")  # NEW: Feature5
            try:  # NEW: Feature5
                etherscan_clients = {  # NEW: Feature5
                    c: EtherscanClient(chain=c)  # NEW: Feature5
                    for c in ETHERSCAN_ALLOWED_CHAINS  # NEW: Feature5
                    if c in CHAIN_CONFIG  # NEW: Feature5
                }  # NEW: Feature5
                correlated_df = self.bridge_detector.correlate_third_party(  # NEW: Feature5
                    at_events, etherscan_clients  # NEW: Feature5
                )  # NEW: Feature5
                results["_correlations"] = correlated_df  # NEW: Feature5
                n_matched = int(correlated_df["correlated"].sum())  # NEW: Feature5
                print(f"  [chain_handoff] Stage 3 complete: "  # NEW: Feature5
                      f"{n_matched}/{len(at_events)} event(s) correlated.")  # NEW: Feature5
            except Exception as e:  # NEW: Feature5
                print(f"  [chain_handoff] Stage 3 failed: {e}")  # NEW: Feature5
                results["_correlations"] = pd.DataFrame()  # NEW: Feature5

        return results

    def print_handoff_results(self, handoff_results: dict):
        """Print a summary of chain_handoff() results."""
        if not handoff_results:
            return
        print(f"\n{'═'*60}")
        print(f"  CROSS-CHAIN HANDOFF RESULTS")
        print(f"{'═'*60}")
        for key, result in handoff_results.items():
            if key.startswith("_"):  # NEW: Feature5 — skip metadata keys (_correlations)
                continue
            chain, addr = key.split(":", 1)
            if "error" in result:
                print(f"\n  ❌ {chain.upper()} / {addr[:16]}... — ERROR: {result['error']}")
                continue
            hops_df  = result.get("hops", pd.DataFrame())
            summary  = result.get("summary", {})
            print(f"\n  ✅ {chain.upper()} / {addr}")
            print(f"     Hops traced  : {summary.get('total_addresses_traced', 0)}")
            print(f"     ETH traced   : {summary.get('total_eth_traced', 0.0):.5f}")
            print(f"     CEX endpoints: {summary.get('exchange_endpoints', 0)}")
            print(f"     Mixer hits   : {summary.get('mixer_endpoints', 0)}")
            tokens = summary.get("token_symbols_seen", [])
            if tokens:
                print(f"     Tokens seen  : {', '.join(tokens)}")
            if not hops_df.empty:
                halted = hops_df[hops_df["expansion_halted"] == True]
                if not halted.empty:
                    print(f"     Halted at    :")
                    for _, h in halted.head(5).iterrows():
                        lbl = h.get("label") or h["address"][:20]
                        print(f"       → {lbl}  ({h['halt_reason']})")

        # NEW: Feature5 — Stage 3 correlation results
        corr_df = handoff_results.get("_correlations")
        if corr_df is not None and not corr_df.empty:
            print(f"\n{'─'*60}")
            print(f"  STAGE 3: AMOUNT+TIMING CORRELATIONS ({len(corr_df)} event(s))")
            print(f"{'─'*60}")
            for _, row in corr_df.iterrows():
                icon   = "✅" if row.get("correlated") else "❌"
                status = row.get("dest_chain_confirmed") or "unknown"
                print(f"\n  {icon}  {row['bridge_name']:30s}  →  {str(row['destination_chain']).upper()}")
                print(f"     Wallet   : {row['wallet']}")
                print(f"     Amount   : {float(row.get('amount_eth') or 0):.5f}")
                if row.get("correlated"):
                    print(f"     Dest tx  : {row.get('dest_tx_hash', 'N/A')}")
                    print(f"     Dest amt : {float(row.get('dest_amount') or 0):.5f}")
                    print(f"     Dest time: {row.get('dest_timestamp', 'N/A')}")
                else:
                    print(f"     Status   : {status}")
        print(f"\n{'═'*60}\n")

# ─────────────────────────────────────────────────────────────────
# MEMPOOL WATCHER — Task 3                                         # NEW: MempoolWatcher
# Subscribes to pending transactions via WebSocket and fires      # NEW: MempoolWatcher
# alerts when a watched address appears as from/to.              # NEW: MempoolWatcher
# ─────────────────────────────────────────────────────────────────

class MempoolWatcher:  # NEW: MempoolWatcher
    """  # NEW: MempoolWatcher
    Monitors the Ethereum mempool via WebSocket for watched addresses.  # NEW: MempoolWatcher
    Blocking — run in a daemon thread for concurrent use.  # NEW: MempoolWatcher
    """  # NEW: MempoolWatcher

    BACKOFF_SEQUENCE = [5, 10, 20, 40, 60]   # seconds  # NEW: MempoolWatcher

    def __init__(self, wss_url: str, watchlist: list):  # NEW: MempoolWatcher
        self._wss_url  = wss_url  # NEW: MempoolWatcher
        self._watchset = {a.lower() for a in watchlist}  # O(1) lookup  # NEW: MempoolWatcher
        self._running  = False  # NEW: MempoolWatcher
        self._enricher = LabelEnricher()  # NEW: MempoolWatcher

    def add_to_watchlist(self, address: str):  # NEW: MempoolWatcher
        self._watchset.add(address.lower())  # NEW: MempoolWatcher

    def remove_from_watchlist(self, address: str):  # NEW: MempoolWatcher
        self._watchset.discard(address.lower())  # NEW: MempoolWatcher

    def stop(self):  # NEW: MempoolWatcher
        self._running = False  # NEW: MempoolWatcher

    def _format_alert(self, tx: dict, matched_address: str, direction: str) -> str:  # NEW: MempoolWatcher
        label_info = self.enricher.lookup(tx.get("to", "") or "")  # type: ignore  # NEW: MempoolWatcher
        to_label   = label_info.get("label") or tx.get("to", "")  # NEW: MempoolWatcher
        gas_gwei   = int(tx.get("gasPrice", 0) or 0) / 1e9  # NEW: MempoolWatcher
        value_eth  = int(tx.get("value", 0) or 0) / 1e18  # NEW: MempoolWatcher
        return (  # NEW: MempoolWatcher
            f"\n[MEMPOOL ALERT] {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"  # NEW: MempoolWatcher
            f"  Address  : {matched_address}  (direction: {direction.upper()})\n"  # NEW: MempoolWatcher
            f"  To       : {tx.get('to', '')}  ({to_label})\n"  # NEW: MempoolWatcher
            f"  Value    : {value_eth:.5f} ETH\n"  # NEW: MempoolWatcher
            f"  Gas Price: {gas_gwei:.1f} gwei\n"  # NEW: MempoolWatcher
            f"  Tx Hash  : {tx.get('hash', '')}\n"  # NEW: MempoolWatcher
            f"  Status   : PENDING"  # NEW: MempoolWatcher
        )  # NEW: MempoolWatcher

    @property  # NEW: MempoolWatcher
    def enricher(self) -> LabelEnricher:  # NEW: MempoolWatcher
        return self._enricher  # NEW: MempoolWatcher

    def _handle_tx(self, w3: Web3, tx_hash: str,  # NEW: MempoolWatcher
                   on_alert, log_file: "str | None"):  # NEW: MempoolWatcher
        try:  # NEW: MempoolWatcher
            tx = w3.eth.get_transaction(tx_hash)  # NEW: MempoolWatcher
            if not tx:  # NEW: MempoolWatcher
                return  # NEW: MempoolWatcher
            from_addr = (tx.get("from") or "").lower()  # NEW: MempoolWatcher
            to_addr   = (tx.get("to")   or "").lower()  # NEW: MempoolWatcher
            matched   = None  # NEW: MempoolWatcher
            direction = None  # NEW: MempoolWatcher
            if from_addr in self._watchset:  # NEW: MempoolWatcher
                matched, direction = from_addr, "from"  # NEW: MempoolWatcher
            elif to_addr in self._watchset:  # NEW: MempoolWatcher
                matched, direction = to_addr, "to"  # NEW: MempoolWatcher
            if not matched:  # NEW: MempoolWatcher
                return  # NEW: MempoolWatcher
            alert = self._format_alert(dict(tx), matched, direction)  # NEW: MempoolWatcher
            if on_alert:  # NEW: MempoolWatcher
                on_alert(dict(tx), matched, direction)  # NEW: MempoolWatcher
            else:  # NEW: MempoolWatcher
                print(alert)  # NEW: MempoolWatcher
            if log_file:  # NEW: MempoolWatcher
                try:  # NEW: MempoolWatcher
                    with open(log_file, "a") as f:  # NEW: MempoolWatcher
                        import json as _json  # NEW: MempoolWatcher
                        f.write(_json.dumps({  # NEW: MempoolWatcher
                            "ts": datetime.now(timezone.utc).isoformat(),  # NEW: MempoolWatcher
                            "matched": matched, "direction": direction,  # NEW: MempoolWatcher
                            "tx_hash": tx_hash,  # NEW: MempoolWatcher
                        }) + "\n")  # NEW: MempoolWatcher
                except Exception:  # NEW: MempoolWatcher
                    pass  # NEW: MempoolWatcher
        except Exception:  # NEW: MempoolWatcher
            pass  # NEW: MempoolWatcher

    def start(self, on_alert=None, log_file: str = None):  # NEW: MempoolWatcher
        """  # NEW: MempoolWatcher
        Blocking subscription loop. Reconnects with exponential backoff.  # NEW: MempoolWatcher
        Run in a daemon thread: threading.Thread(target=watcher.start, daemon=True).start()  # NEW: MempoolWatcher
        """  # NEW: MempoolWatcher
        self._running  = True  # NEW: MempoolWatcher
        attempt        = 0  # NEW: MempoolWatcher
        print(f"[MempoolWatcher] Starting on {self._wss_url[:40]}... "  # NEW: MempoolWatcher
              f"({len(self._watchset)} addresses)")  # NEW: MempoolWatcher

        while self._running:  # NEW: MempoolWatcher
            try:  # NEW: MempoolWatcher
                w3 = Web3(Web3.WebsocketProvider(  # NEW: MempoolWatcher
                    self._wss_url, websocket_timeout=60  # NEW: MempoolWatcher
                ))  # NEW: MempoolWatcher
                if not w3.is_connected():  # NEW: MempoolWatcher
                    raise ConnectionError("WebSocket did not connect")  # NEW: MempoolWatcher

                print("[MempoolWatcher] Connected. Subscribing to pending txs...")  # NEW: MempoolWatcher
                attempt = 0  # reset on successful connect  # NEW: MempoolWatcher

                sub = w3.eth.filter("pending")  # NEW: MempoolWatcher
                while self._running:  # NEW: MempoolWatcher
                    for tx_hash in sub.get_new_entries():  # NEW: MempoolWatcher
                        if not self._running:  # NEW: MempoolWatcher
                            break  # NEW: MempoolWatcher
                        self._handle_tx(w3, tx_hash.hex() if hasattr(tx_hash, "hex") else tx_hash,  # NEW: MempoolWatcher
                                        on_alert, log_file)  # NEW: MempoolWatcher
                    time.sleep(0.1)  # NEW: MempoolWatcher

            except Exception as e:  # NEW: MempoolWatcher
                if not self._running:  # NEW: MempoolWatcher
                    break  # NEW: MempoolWatcher
                wait = self.BACKOFF_SEQUENCE[min(attempt, len(self.BACKOFF_SEQUENCE) - 1)]  # NEW: MempoolWatcher
                print(f"[MempoolWatcher] Connection error (attempt {attempt + 1}): {e}")  # NEW: MempoolWatcher
                print(f"[MempoolWatcher] Reconnecting in {wait}s...")  # NEW: MempoolWatcher
                time.sleep(wait)  # NEW: MempoolWatcher
                attempt += 1  # NEW: MempoolWatcher

        print("[MempoolWatcher] Stopped.")  # NEW: MempoolWatcher

def _non_negative_int(value):
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def _token_triage_coverage(trace_tokens, entries, start_block, end_block):
    erc20_fetches = [
        entry for entry in entries
        if entry.get("transaction_type") == "erc20"
    ]
    if not trace_tokens:
        return {
            "status": "disabled",
            "reason": "disabled_by_request",
            "coverage_status": "disabled",
            "fetches": [],
        }
    if not erc20_fetches:
        return {
            "status": "unavailable",
            "reason": "no_erc20_fetches",
            "coverage_status": "not_fetched",
            "fetches": [],
        }
    if any(entry.get("local_limit_reached") for entry in erc20_fetches):
        coverage_status = "local_cap_reached"
    elif (
        start_block > 0
        or end_block < EtherscanClient.TRACE_MAX_BLOCK
    ):
        coverage_status = "bounded_range_provider_unverified"
    else:
        coverage_status = "pagination_exhausted_provider_unverified"
    return {
        "status": "available",
        "reason": None,
        "coverage_status": coverage_status,
        "fetches": erc20_fetches,
    }


def _parse_trace_cli_args(argv):
    parser = argparse.ArgumentParser(
        description="Trace native-asset and token flows across wallet hops."
    )
    parser.add_argument("trace_args", nargs="*")
    parser.add_argument(
        "--include-seed-opposite-direction-candidates",
        action="store_true",
        help="include opposite-direction seed edges for candidate matching only",
    )
    parser.add_argument("--start-block", type=_non_negative_int, default=0)
    parser.add_argument(
        "--end-block",
        type=_non_negative_int,
        default=EtherscanClient.TRACE_MAX_BLOCK,
    )
    parser.add_argument(
        "--seed-record-cap",
        type=_non_negative_int,
        default=0,
        help="maximum records per type at the seed (0 means unlimited)",
    )
    parser.add_argument(
        "--max-token-balance-queries",
        type=_non_negative_int,
        default=10,
        help="maximum new Etherscan tokenbalance calls per trace",
    )
    parser.add_argument(
        "--no-token-tracing",
        dest="trace_tokens",
        action="store_false",
        help="skip ERC-20 history requests",
    )
    parser.set_defaults(trace_tokens=True)
    args = parser.parse_args(argv)
    if not args.trace_args:
        parser.error("an address is required")
    if len(args.trace_args) > 6:
        parser.error("expected at most 6 positional trace arguments")
    if args.end_block < args.start_block:
        parser.error("--end-block must be greater than or equal to --start-block")

    positional = args.trace_args
    min_usd_arg = positional[5] if len(positional) > 5 else ""
    return {
        "target": positional[0],
        "direction": positional[1] if len(positional) > 1 else "forward",
        "max_depth": int(positional[2]) if len(positional) > 2 else 3,
        "min_eth": float(positional[3]) if len(positional) > 3 else 0.001,
        "chain": positional[4] if len(positional) > 4 else "ethereum",
        "min_usd": float(min_usd_arg)
        if min_usd_arg not in ("", "None") else None,
        "include_seed_opposite_direction_candidates":
            args.include_seed_opposite_direction_candidates,
        "start_block": args.start_block,
        "end_block": args.end_block,
        "seed_max_records": args.seed_record_cap,
        "trace_tokens": args.trace_tokens,
        "max_token_balance_queries": args.max_token_balance_queries,
    }


def write_token_triage_artifacts(result, out_dir, short, direction):
    token_df = result.get("token_flows", pd.DataFrame())
    token_positions = result.get("token_positions", [])
    os.makedirs(out_dir, exist_ok=True)

    if not token_df.empty:
        token_path = os.path.join(out_dir, f"token_flows_{short}_{direction}.csv")
        token_df.to_csv(token_path, index=False)
        print(f"[+] Complete token transfer evidence saved: {token_path}")

        candidate_mask = (
            token_df["is_candidate"].fillna(False).astype(bool)
            if "is_candidate" in token_df
            else pd.Series(False, index=token_df.index)
        )
        candidate_df = token_df.loc[candidate_mask]
        candidate_path = os.path.join(
            out_dir, f"token_flows_{short}_{direction}_candidates.csv"
        )
        candidate_df.to_csv(candidate_path, index=False)
        print(f"[+] Token candidate transfer rows saved: {candidate_path}")

        signal_path = os.path.join(
            out_dir, f"token_flows_{short}_{direction}_signal.csv"
        )
        candidate_df.to_csv(signal_path, index=False)

    if token_positions:
        positions_path = os.path.join(
            out_dir, f"token_positions_{short}_{direction}.csv"
        )
        pd.DataFrame(token_positions).to_csv(positions_path, index=False)
        print(f"[+] Contract-keyed token triage saved: {positions_path}")

    import json
    token_triage_path = os.path.join(
        out_dir, f"token_triage_{short}_{direction}.json"
    )
    token_triage_payload = {
        "status": result.get("token_triage_status", "unavailable"),
        "reason": result.get("token_triage_coverage", {}).get("reason"),
        "coverage_status": result.get("token_triage_coverage", {}).get(
            "coverage_status", "unknown"
        ),
        "transfer_event_count": (
            len(token_df)
            if result.get("token_triage_status") == "available" else None
        ),
        "positions": token_positions,
        "balance_queries": result.get("token_balance_queries", {}),
        "price_states": result.get("token_price_states", {}),
        "fetch_scope": result.get("fetch_scope", {}),
        "fetches": result.get("token_triage_coverage", {}).get("fetches", []),
    }
    temporary_path = f"{token_triage_path}.tmp"
    with open(temporary_path, "w", encoding="utf-8") as token_triage_file:
        json.dump(token_triage_payload, token_triage_file, ensure_ascii=False)
    os.replace(temporary_path, token_triage_path)
    print(f"[+] Token triage status saved: {token_triage_path}")


def main(argv=None):
    options = _parse_trace_cli_args(argv)
    target = options["target"]
    direction = options["direction"]
    tracer = MultiHopTracer(chain=options["chain"])
    result = tracer.trace(
        seed_address=target,
        max_depth=options["max_depth"],
        direction=options["direction"],
        min_eth=options["min_eth"],
        max_nodes=100,
        min_usd=options["min_usd"],
        include_seed_opposite_direction_candidates=
            options["include_seed_opposite_direction_candidates"],
        start_block=options["start_block"],
        end_block=options["end_block"],
        seed_max_records=options["seed_max_records"],
        trace_tokens=options["trace_tokens"],
        max_token_balance_queries=options["max_token_balance_queries"],
    )
    tracer.print_trace(result)

    short = f"{target[:8]}...{target[-4:]}"
    out_dir = os.path.join(_SCRIPT_DIR, short)
    os.makedirs(out_dir, exist_ok=True)

    # Expand to one row per transaction so the frontend can draw
    # individual edges between the same node pairs (like Breadcrumbs)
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

    if edge_rows:
        path = os.path.join(out_dir, f"trace_{short}_{direction}.csv")
        pd.DataFrame(edge_rows).to_csv(path, index=False)
        print(f"[+] Edge list saved ({len(edge_rows)} rows): {path}")
    else:
        print("[!!] No edges to save — graph was empty")

    bridge_df = result.get("bridge_events", pd.DataFrame())
    if not bridge_df.empty:
        bridge_path = os.path.join(out_dir, f"bridge_events_{short}_{direction}.csv")
        bridge_df.to_csv(bridge_path, index=False)
        print(f"[+] Bridge events saved: {bridge_path}")

    write_token_triage_artifacts(result, out_dir, short, direction)


if __name__ == "__main__":
    main()