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

Usage:
    from multi_hop_tracer import MultiHopTracer
    tracer = MultiHopTracer()                        # Ethereum (default)
    tracer = MultiHopTracer(chain="bsc")             # BNB Smart Chain
    result = tracer.trace("0xSTART_ADDRESS", max_depth=3, direction="forward")
    tracer.print_trace(result)

CLI:
    python multi_hop_tracer.py <address> [forward|backward] [max_depth] [min_eth] [chain]
    python multi_hop_tracer.py 0xABC123 backward 3 0.001 ethereum
    python multi_hop_tracer.py 0xABC123 forward  2 0.01  bsc
"""

import os
import sys
import time
import pandas as pd
import networkx as nx
from collections import deque
from datetime import datetime, timezone
from dotenv import load_dotenv
from web3 import Web3

from wallet_investigator import (
    EtherscanClient,
    DataNormalizer,
    LabelEnricher,
    GraphBuilder,
    KNOWN_LABELS,
    CHAIN_CONFIG,
    ETHERSCAN_V2_URL,
)

load_dotenv()


# ─────────────────────────────────────────────────────────────────
# VOLUME-AWARE ETHERSCAN CLIENT
# ─────────────────────────────────────────────────────────────────

class VolumeAwareEtherscanClient(EtherscanClient):
    """
    Extends EtherscanClient with a single-page volume probe.
    Works across all supported chains — URL is inherited from chain config.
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
        self.unknown_high_volume = []   # collects addresses for manual review

    def classify(self, address: str) -> dict:
        addr       = address.lower()
        label_info = self.enricher.lookup(addr)
        category   = label_info.get("category")
        label      = label_info.get("label") or label_info.get("ens")

        if category in self.HALT_CATEGORIES:
            return self._halt(addr, category, label, f"Known {category}: {label}")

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

        volume_halt = self._check_volume(addr)
        if volume_halt:
            return volume_halt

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
            probe = self.etherscan.get_normal_transactions_probe(addr)

            if len(probe) < 10_000:
                return None

            is_contract = self._is_contract(addr)

            if is_contract:
                self.unknown_high_volume.append({
                    "address": addr,
                    "nonce":   None,
                    "reason":  "high_volume_contract",
                    "chain":   self.etherscan.chain_name,
                })
                print(f"    [!!] UNKNOWN HIGH-VOLUME CONTRACT logged for review: {addr}")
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

            print(f"    [>>] Moderately active ({nonce:,} outgoing txs) — proceeding")
            return None

        except Exception as e:
            print(f"    [!!] Volume check failed for {addr[:12]}: {e} — proceeding")
            return None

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
    }


# ─────────────────────────────────────────────────────────────────
# MULTI-HOP TRACER
# ─────────────────────────────────────────────────────────────────

class MultiHopTracer:
    """
    BFS-based multi-hop fund tracer with intelligent halt logic.
    Supports Ethereum and all Etherscan-compatible chains.

    Examples:
        tracer = MultiHopTracer()                  # Ethereum
        tracer = MultiHopTracer(chain="bsc")       # BNB Smart Chain
        tracer = MultiHopTracer(chain="polygon")   # Polygon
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

        self.etherscan  = VolumeAwareEtherscanClient(api_key=etherscan_key, chain=chain)
        self.enricher   = LabelEnricher(w3=self.w3)
        self.normalizer = DataNormalizer()
        self.classifier = NodeClassifier(self.enricher, self.w3, self.etherscan)
        self.grapher    = GraphBuilder()

    # ── CORE TRACE ───────────────────────────────────────────────

    def trace(
        self,
        seed_address:  str,
        max_depth:     int   = 3,
        min_eth:       float = 0.001,
        max_nodes:     int   = 100,
        direction:     str   = "forward",
        sleep_between: float = 0.3,
    ) -> dict:
        print(f"\n{'='*60}")
        print(f"  MULTI-HOP TRACE")
        print(f"  Seed       : {seed_address}")
        print(f"  Chain      : {self.chain.upper()} ({self.chain_cfg['native_token']})")
        print(f"  Direction  : {direction}")
        print(f"  Max depth  : {max_depth}")
        print(f"  Min value  : {min_eth} {self.chain_cfg['native_token']}")
        print(f"  Vol. limit : nonce > {NodeClassifier.HIGH_VOLUME_THRESHOLD:,}")
        print(f"{'='*60}\n")

        seed    = seed_address.lower()
        G       = nx.DiGraph()
        hops    = {}
        queue   = deque([(seed, 0, None)])
        visited = set()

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

            time.sleep(sleep_between)
            raw_txs = self.etherscan.get_normal_transactions(current_addr)

            if not raw_txs:
                hops[current_addr] = make_hop(
                    address=current_addr, depth=depth, parent=parent,
                    classification=cl["classification"], label=label,
                    tx_count=0, eth_in=0.0, eth_out=0.0,
                    first_seen=None, last_seen=None,
                )
                continue

            df      = self.normalizer.normal_txs(raw_txs, current_addr)
            eth_in  = df[df["direction"] == "in"]["value_eth"].sum()
            eth_out = df[df["direction"] == "out"]["value_eth"].sum()

            hops[current_addr] = make_hop(
                address=current_addr, depth=depth, parent=parent,
                classification=cl["classification"], label=label,
                tx_count=len(df), eth_in=eth_in, eth_out=eth_out,
                first_seen=df["timeStamp"].min() if not df.empty else None,
                last_seen=df["timeStamp"].max()  if not df.empty else None,
            )

            sig = df[(df["value_eth"] >= min_eth) & (df["isError"] == 0)]
            for _, tx in sig.iterrows():
                if tx["from"] and tx["to"]:
                    G.add_edge(
                        tx["from"], tx["to"],
                        weight=tx["value_eth"],
                        tx_hash=tx["hash"],
                        block=tx["blockNumber"],
                    )

            if direction == "forward":
                flows = df[
                    (df["direction"] == "out") &
                    (df["value_eth"] >= min_eth) &
                    (df["isError"] == 0)
                ]
                next_addresses = flows["to"].dropna().unique()
            else:
                flows = df[
                    (df["direction"] == "in") &
                    (df["value_eth"] >= min_eth) &
                    (df["isError"] == 0)
                ]
                next_addresses = flows["from"].dropna().unique()

            for next_addr in next_addresses:
                if next_addr and next_addr not in visited:
                    queue.append((next_addr, depth + 1, current_addr))

        for node in G.nodes():
            info = self.enricher._cache.get(node.lower())
            if info is None:
                info = KNOWN_LABELS.get(node.lower())
                if info:
                    info = {"label": info["label"], "is_cex": info["category"] == "cex",
                            "is_mixer": info["category"] == "mixer"}
                else:
                    info = {}
            G.nodes[node]["label"]    = info.get("label") or info.get("ens") or ""
            G.nodes[node]["is_cex"]   = info.get("is_cex", False)
            G.nodes[node]["is_mixer"] = info.get("is_mixer", False)

        hops_df = pd.DataFrame(list(hops.values()))
        summary = self._build_summary(seed, hops_df, G)

        # DEBUG
        print(f"[DEBUG] unknown_high_volume list: {self.classifier.unknown_high_volume}")   

        # ── Export unknown high-volume addresses for manual review ──
        unknown_hv = self.classifier.unknown_high_volume
        if unknown_hv:
            hv_df = pd.DataFrame(unknown_hv).drop_duplicates(subset="address")

            # Build wallet folder path — same convention as wallet_investigator.py
            short    = f"{seed_address[:8]}...{seed_address[-4:]}"
            hv_dir   = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                short
            )
            os.makedirs(hv_dir, exist_ok=True)

            hv_path  = os.path.join(hv_dir, f"unknown_high_volume_{self.chain}.csv")

            # Append to existing file so it accumulates across runs
            if os.path.exists(hv_path):
                existing = pd.read_csv(hv_path)
                hv_df    = pd.concat([existing, hv_df]).drop_duplicates(subset="address")

            hv_df.to_csv(hv_path, index=False)

            print(f"\n[+] {len(unknown_hv)} unknown high-volume address(es) logged.")
            print(f"    Saved to : {hv_path}")
            print(f"    Review each on Etherscan and add to KNOWN_LABELS if identified.")
            print()
            for entry in unknown_hv:
                nonce_str = f"nonce={entry['nonce']:,}" if entry["nonce"] else "contract"
                print(f"    https://etherscan.io/address/{entry['address']}  ({nonce_str})")


        return {
            "seed":                seed,
            "chain":               self.chain,
            "direction":           direction,
            "hops":                hops_df,
            "graph":               G,
            "summary":             summary,
            "unknown_high_volume": pd.DataFrame(unknown_hv).drop_duplicates(subset="address")
                                   if unknown_hv else pd.DataFrame(),
        }

    # ── PEEL CHAIN DETECTOR ──────────────────────────────────────

    def detect_peel_chain(self, G, hops_df, min_length=3):
        chains           = []
        peel_candidates  = []
        visited_in_chain = set()

        for node in G.nodes():
            hop = hops_df[hops_df["address"] == node]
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

    # ── PATH FINDER ──────────────────────────────────────────────

    def find_paths_to_exchanges(self, G, seed, cutoff=6):
        exchange_nodes = [n for n in G.nodes() if G.nodes[n].get("is_cex")]
        all_paths      = []

        for exchange in exchange_nodes:
            try:
                for path in nx.all_simple_paths(G, seed.lower(), exchange, cutoff=cutoff):
                    total_eth = sum(
                        G.edges.get((path[i], path[i+1]), {}).get("weight", 0.0)
                        for i in range(len(path) - 1)
                    )
                    all_paths.append({
                        "destination":       exchange,
                        "destination_label": G.nodes[exchange].get("label", exchange),
                        "hops":              len(path) - 1,
                        "path":              path,
                        "total_eth":         total_eth,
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

    # ── SUMMARY BUILDER ──────────────────────────────────────────

    def _build_summary(self, seed, hops_df, G) -> dict:
        if hops_df.empty:
            return {}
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
            "total_eth_traced":       G.size(weight="weight"),
        }

    # ── REPORT PRINTER ───────────────────────────────────────────

    def print_trace(self, result: dict):
        seed    = result["seed"]
        hops_df = result["hops"]
        G       = result["graph"]
        summary = result["summary"]
        token   = self.chain_cfg["native_token"]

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
        print(f"  Total {token} traced    : {summary.get('total_eth_traced', 0.0):.4f}")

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
                print(f"    {token} In         : {hop['eth_in']:.4f}")
                print(f"    {token} Out        : {hop['eth_out']:.4f}")
                print(f"    Retained       : {hop['retention_eth']:.4f}")
                if hop["expansion_halted"]:
                    print(f"    Halt reason    : {hop['halt_reason']}")

        paths = self.find_paths_to_exchanges(G, seed)
        if paths:
            print(f"\n{'─'*60}")
            print(f"  PATHS TO EXCHANGES")
            print(f"{'─'*60}")
            for p in paths[:5]:
                print(f"\n  → {p['destination_label']}  "
                      f"({p['hops']} hops, {p['total_eth']:.4f} {token})")
                print(f"    Path: {' → '.join([a[:10] for a in p['path']])}")

        print(f"\n{'═'*60}\n")


# ─────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────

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

    edges = [
        {"from": u, "to": v, "weight": d.get("weight", 0)}
        for u, v, d in result["graph"].edges(data=True)
    ]
    short   = f"{target[:8]}...{target[-4:]}"
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), short)
    os.makedirs(out_dir, exist_ok=True)

    if edges:
        path = os.path.join(out_dir, f"trace_{short}_{direction}.csv")
        pd.DataFrame(edges).to_csv(path, index=False)
        print(f"[+] Edge list saved: {path}")
    else:
        print("[!!] No edges to save — graph was empty")