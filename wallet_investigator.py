"""
wallet_investigator.py
======================
Production-grade wallet investigation class.
Wraps all data collection, enrichment, and analysis into a single workflow.

Usage:
    from wallet_investigator import WalletInvestigator
    inv = WalletInvestigator()                          # Ethereum (default)
    inv = WalletInvestigator(chain="bsc")               # BNB Smart Chain
    inv = WalletInvestigator(chain="polygon")           # Polygon
    report = inv.investigate("0xADDRESS")
"""
# =============================================================================
# CHANGE LOG
# Feature 1  — Privacy protocol addresses (Railgun, Aztec Connect, Umbra,
#               Privacy Pools) added to KNOWN_LABELS under category "mixer"
# Feature 2  — SanctionsChecker class (OFAC SDN download, caching,
#               is_sanctioned, check_df, degrees_from_sanctioned);
#               SANCTIONS_HIT / SANCTIONS_PROXIMITY risk flags appended to
#               get_risk_flags(); SANCTIONS SCREENING section appended to
#               print_report()
# Feature 3  — PriceOracle class (DefiLlama, _cache/prices.json);
#               enrich_usd=False param on investigate(); USD display appended
#               to VOLUME and BALANCE SHEET sections in print_report()
# Feature 4  — ClusterAnalyzer class (common-input-ownership heuristic,
#               nx.connected_components); defined here, integrated in
#               multi_hop_tracer.py
# Feature 5  — BridgeDetector.correlate_third_party() method for Stage 3
#               amount+timing bridge correlation; ETHERSCAN_ALLOWED_CHAINS
#               constant added near CHAIN_CONFIG
# Feature 6  — GraphBuilder.export_graph() static method (GEXF + GraphML);
#               graph_exports key added to investigate() return dict;
#               export paths appended to print_report()
# Feature 7  — ReportExporter class (reportlab PDF); export_pdf=False param
#               on investigate(); pdf_report key added to return dict
#               New dependency: pip install reportlab (already installed)
# Feature 8  — MempoolWatcher class (WebSocket pending tx alerts, backoff
#               reconnection); WalletInvestigator.get_watchlist() added
# RiskLabelSupplement — known_labels_supplement.json (written by
#               scripts/seed_risk_labels.py from Dune labels.owner_addresses)
#               merged into KNOWN_LABELS at import; hardcoded entries win
#
# NOT TOUCHED: DataNormalizer, EtherscanClient._paginate(),
#              PatternDetector, KNOWN_SELECTORS, existing risk flag logic,
#              existing print_report() sections (all new sections appended)
# =============================================================================

import os
import sys
import json
import hashlib  # NEW: ExportManifest
import tempfile  # NEW: ExportManifest
import time
import shutil  # NEW: Checkpoint cleanup + disk space check
import requests
import pandas as pd
import numpy as np
import networkx as nx
from collections import deque  # NEW: Feature2 (SanctionsChecker.degrees_from_sanctioned)

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from dotenv import load_dotenv
from web3 import Web3
from core.contracts import BalanceSheetMetadata, ProviderState

load_dotenv()

# ── Optional dependency: reportlab (Feature 7 — PDF export) ──  # NEW: Feature7
# pip install reportlab
try:  # NEW: Feature7
    from reportlab.lib.pagesizes import letter  # NEW: Feature7
    from reportlab.platypus import (  # NEW: Feature7
        SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak  # NEW: Feature7
    )  # NEW: Feature7
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle  # NEW: Feature7
    from reportlab.lib import colors as rl_colors  # NEW: Feature7
    from reportlab.lib.units import inch  # NEW: Feature7
    from reportlab.graphics.shapes import Drawing, Rect, String  # NEW: Feature7
    _REPORTLAB_AVAILABLE = True  # NEW: Feature7
except ImportError:  # NEW: Feature7
    _REPORTLAB_AVAILABLE = False  # NEW: Feature7

# ─────────────────────────────────────────────────────────────────
# SCRIPT DIRECTORY — all output paths resolve relative to this
# ─────────────────────────────────────────────────────────────────
_SCRIPT_DIR     = os.path.dirname(os.path.abspath(__file__))
_CHECKPOINT_DIR = os.path.join(_SCRIPT_DIR, "checkpoints")

# ─────────────────────────────────────────────────────────────────
# CHAIN CONFIG
# ─────────────────────────────────────────────────────────────────

CHAIN_CONFIG = {
    "ethereum": {
        "chain_id":      1,
        "native_token":  "ETH",
        "rpc_env_var":   "ALCHEMY_MAINNET_URL",
        "explorer_name": "Etherscan",
    },
    "bsc": {
        "chain_id":      56,
        "native_token":  "BNB",
        "rpc_env_var":   "BSC_RPC_URL",
        "explorer_name": "BscScan",
    },
    "polygon": {
        "chain_id":      137,
        "native_token":  "MATIC",
        "rpc_env_var":   "POLYGON_RPC_URL",
        "explorer_name": "PolygonScan",
    },
    "arbitrum": {
        "chain_id":      42161,
        "native_token":  "ETH",
        "rpc_env_var":   "ARBITRUM_RPC_URL",
        "explorer_name": "Arbiscan",
    },
    "base": {
        "chain_id":      8453,
        "native_token":  "ETH",
        "rpc_env_var":   "BASE_RPC_URL",
        "explorer_name": "BaseScan",
    },
    "optimism": {
        "chain_id":      10,
        "native_token":  "ETH",
        "rpc_env_var":   "OPTIMISM_RPC_URL",
        "explorer_name": "Optimistic Etherscan",
    },
    "avalanche": {
        "chain_id":      43114,
        "native_token":  "AVAX",
        "rpc_env_var":   "AVALANCHE_RPC_URL",
        "explorer_name": "Snowscan",
    },
}

ETHERSCAN_V2_URL = "https://api.etherscan.io/v2/api"

# Chains available on the free Etherscan V2 plan.             # NEW: Feature5
# Gate ALL new cross-chain API calls behind this allowlist.   # NEW: Feature5
ETHERSCAN_ALLOWED_CHAINS = {"ethereum", "arbitrum", "polygon"}  # NEW: Feature5

# ─────────────────────────────────────────────────────────────────
# KNOWN LABELS DATABASE
# ─────────────────────────────────────────────────────────────────

KNOWN_LABELS = {
    # ── Centralized Exchanges ─────────────────────────────────────
    "0x28c6c06298d514db089934071355e5743bf21d60": {"label": "Binance Hot Wallet 14",         "category": "cex"},
    "0x21a31ee1afc51d94c2efccaa2092ad1028285549": {"label": "Binance Hot Wallet 15",         "category": "cex"},
    "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": {"label": "Binance Hot Wallet 6",          "category": "cex"},
    "0x0d0707963952f2fba59dd06f2b425ace40b492fe": {"label": "Gate.io Hot Wallet",            "category": "cex"},
    "0x2910543af39aba0cd09dbb2d50200b3e800a63d2": {"label": "Kraken Hot Wallet",             "category": "cex"},
    "0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43": {"label": "Coinbase Hot Wallet",           "category": "cex"},
    "0x77696bb39917c91a0c3d2f8c0b58da38d580fc3d": {"label": "Coinbase 2",                    "category": "cex"},
    "0xf89d7b9c864f589bbf53a82105107622b35eaa40": {"label": "Bybit Hot Wallet",              "category": "cex"},
    "0x56eddb7aa87536c09ccc2793473599fd21a8b17f": {"label": "Binance Hot Wallet 17",         "category": "cex"},
    "0x9696f59e4d72e237be84ffd425dcad154bf96976": {"label": "Binance Hot Wallet 18",         "category": "cex"},
    "0xa9ac43f5b5e38155a288d1a01d2cbc4478e14573": {"label": "OKX Hot Wallet 3",              "category": "cex"},
    "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b": {"label": "OKX Hot Wallet 1",              "category": "cex"},
    "0x98ec059dc3adfbdd63429454aeb0c990fba4a128": {"label": "OKX Hot Wallet 2",              "category": "cex"},
    "0xf3b0073e3a7f747c7a38b36b805247b222c302a4": {"label": "OKX Hot Wallet 4",              "category": "cex"},
    "0x3b9089e1ef73af65c9af13b7f6cf9fcb9f421e25": {"label": "OKX Hot Wallet 5",              "category": "cex"},
    "0x3f5ce5fbfe3e9af3971dd833d26ba9b5c936f0be": {"label": "Binance Hot Wallet 1",          "category": "cex"},
    "0xf977814e90da44bfa03b6295a0616a897441acec": {"label": "Binance Hot Wallet 20",         "category": "cex"},
    "0xa180fe01b906a1be37be6c534a3300785b20d947": {"label": "Binance Hot Wallet 16",         "category": "cex"},
    "0x1fbe2acee135d991592f167ac371f3dd893a508b": {"label": "Binance Hot Wallet 19",         "category": "cex"},
    "0x161ba15a5f335c9f06bb5bbb0a9ce14076fbb645": {"label": "Binance Hot Wallet 11",         "category": "cex"},
    "0xe9f7ecae3a53d2a67105292894676b00d1fab785": {"label": "Kraken Hot Wallet 1",           "category": "cex"},
    "0xf30ba13e4b04ce5dc4d254ae5fa95477800f0eb0": {"label": "Kraken Hot Wallet 2",           "category": "cex"},
    "0x05ff6964d21e5dae3b1010d5ae0465b3c450f381": {"label": "Kraken Hot Wallet 4",           "category": "cex"},
    "0x267be1c1d684f78cb4f6a176c4911b741e4ffdc0": {"label": "Kraken 4",                      "category": "cex"},
    "0xbaed383ede0e5d9d72430661f3285daa77e9439f": {"label": "Bybit Hot Wallet 6",          "category": "cex"},

    # ── Uniswap ───────────────────────────────────────────────────
    "0x7a250d5630b4cf539739df2c5dacb4c659f2488d": {"label": "Uniswap V2 Router",             "category": "defi"},
    "0xe592427a0aece92de3edee1f18e0157c05861564": {"label": "Uniswap V3 Router",             "category": "defi"},
    "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45": {"label": "Uniswap V3 Router 2",           "category": "defi"},
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad": {"label": "Uniswap Universal Router",      "category": "defi"},
    "0xef1c6e67703c7bd7107eed8303fbe6ec2554bf6b": {"label": "Uniswap Universal Router V2",   "category": "defi"},
    "0x5e1f62dac767b0491e3ce72469c217365d5b48cc": {"label": "Uniswap Universal Router V3",   "category": "defi"},
    "0x66a9893cc07d91d95644aedd05d03f95e1dba8af": {"label": "Uniswap Universal Router V4",   "category": "defi"},
    "0x000000000022d473030f116ddee9f6b43ac78ba3": {"label": "Uniswap Permit2",               "category": "defi"},
    "0x1f98431c8ad98523631ae4a59f267346ea31f984": {"label": "Uniswap V3 Factory",            "category": "defi"},
    "0xc36442b4a4522e871399cd717abdd847ab11fe88": {"label": "Uniswap V3 Positions NFT",      "category": "defi"},
    "0xbd216513d74c8cf14cf4747e6aaa6420ff64ee9e": {"label": "Uniswap V4: Position Manager",   "category": "defi"},

    # ── 1inch ─────────────────────────────────────────────────────
    "0x111111125421ca6dc452d289314280a0f8842a65": {"label": "1inch Router V6",               "category": "defi"},
    "0x1111111254eeb25477b68fb85ed929f73a960582": {"label": "1inch Router V5",               "category": "defi"},
    "0x1111111254fb6c44bac0bed2854e76f90643097d": {"label": "1inch Router V4",               "category": "defi"},
    "0x11111112542d85b3ef69ae05771c2dccff4faa26": {"label": "1inch Router V3",               "category": "defi"},

    # ── SushiSwap ─────────────────────────────────────────────────
    "0xd9e1ce17f2641f24ae83637ab66a2cca9c378b9f": {"label": "SushiSwap V2 Router",          "category": "defi"},
    "0x1b02da8cb0d097eb8d57a175b88c7d8b47997506": {"label": "SushiSwap V2 Router (L2)",     "category": "defi"},
    "0x0be0f7e9b315a6d6cb89a4f67df98fbe49e69c55": {"label": "SushiSwap V3 Router",          "category": "defi"},

    # ── Curve ─────────────────────────────────────────────────────
    "0x99a58482bd75cbab83b27ec03ca68ff489b5788f": {"label": "Curve Router",                 "category": "defi"},
    "0xf0d4c12a5768d806021f80a262b4d39d26c58b8d": {"label": "Curve Router V1.1",            "category": "defi"},
    "0xd51a44d3fae010294c616388b506acda1bfaae46": {"label": "Curve Tricrypto Pool",         "category": "defi"},
    "0xbebc44782c7db0a1a60cb6fe97d0b483032ff1c7": {"label": "Curve 3Pool",                  "category": "defi"},
    "0xa5407eae9ba41422680e2e00537571bcc53efbfd": {"label": "Curve sUSD Pool",              "category": "defi"},

    # ── Balancer ──────────────────────────────────────────────────
    "0xba12222222228d8ba445958a75a0704d566bf2c8": {"label": "Balancer V2 Vault",            "category": "defi"},
    "0xe39b5e3b6d74016b2f6a9673d7d7493b6df549d0": {"label": "Balancer V3 Vault",            "category": "defi"},

    # ── Paraswap ──────────────────────────────────────────────────
    "0xdef171fe48cf0115b1d80b88dc8eab59176fee57": {"label": "Paraswap V5 Router",           "category": "defi"},
    "0x216b4b4ba9f3e719726886d34a177484278bfcae": {"label": "Paraswap V6 Router",           "category": "defi"},
    "0x6a000f20005980200259b80c5102003040001068": {"label": "Paraswap V6.2 Router",         "category": "defi"},

    # ── OpenOcean ─────────────────────────────────────────────────
    "0x6352a56caadc4f1e25cd6c75970fa768a3304e64": {"label": "OpenOcean Exchange",           "category": "defi"},
    "0xed33259a056f4fb449ffb7b7e2ecb43a9b5685bf": {"label": "OpenOcean Router V2",          "category": "defi"},

    # ── KyberSwap ─────────────────────────────────────────────────
    "0x6131b5fae19ea4f9d964eac0408e4408b66337b5": {"label": "KyberSwap Router",             "category": "defi"},
    "0x617dee16b86534a5d792a4d7a62fb491b544111e": {"label": "KyberSwap Meta Aggregator",    "category": "defi"},

    # ── CoW Protocol / 0x ─────────────────────────────────────────
    "0x9008d19f58aabd9ed0d60971565aa8510560ab41": {"label": "CoW Protocol Settlement",      "category": "defi"},
    "0x40a50cf069e992aa4536211b23f286ef88752187": {"label": "CoW Protocol ETH Flow",        "category": "defi"},
    "0xba3cb449bd2b4adddbc894d8697f5170800eadec": {"label": "CoW Protocol ETH Flow 2",      "category": "defi"},
    "0xdef1c0ded9bec7f1a1670819833240f027b25eff": {"label": "0x Exchange Proxy",            "category": "defi"},
    "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca": {"label": "0x Exchange Proxy V4",        "category": "defi"},

    # ── Aave ──────────────────────────────────────────────────────
    "0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2": {"label": "Aave V3 Pool",                "category": "defi"},
    "0x7d2768de32b0b80b7a3454c06bdac94a69ddc7a9": {"label": "Aave V2 Pool",                "category": "defi"},
    "0x398ec7346dcd622edc5ae82352f02be94c62d119": {"label": "Aave V1 Pool",                "category": "defi"},

    # ── Compound ──────────────────────────────────────────────────
    "0x3d9819210a31b4961b30ef54be2aed79b9c9cd3b": {"label": "Compound Comptroller",        "category": "defi"},
    "0xc3d688b66703497daa19211eedff47f25384cdc3": {"label": "Compound V3 USDC",            "category": "defi"},

    # ── MakerDAO / Sky ────────────────────────────────────────────
    "0x9759a6ac90977b93b58547b4a71c78317f391a28": {"label": "MakerDAO DaiJoin",            "category": "defi"},
    "0x83f20f44975d03b1b09e64809b757c47f942beea": {"label": "Sky sDAI",                    "category": "defi"},

    # ── Lido ──────────────────────────────────────────────────────
    "0xae7ab96520de3a18e5e111b5eaab095312d7fe84": {"label": "Lido stETH",                  "category": "defi"},
    "0x889edc2edab5f40e902b864ad4d7ade8e412f9b1": {"label": "Lido Withdrawals",            "category": "defi"},

    # ── EigenLayer ────────────────────────────────────────────────
    "0x858646372cc42e1a627be943e3ab02bc4e485a34": {"label": "EigenLayer Strategy Manager", "category": "defi"},
    "0x39053d51b77dc0d36036fc1fcc8cb819df8ef37a": {"label": "EigenLayer Delegation",       "category": "defi"},

    # ── Pendle ────────────────────────────────────────────────────
    "0x888888888889758f76e7103c6cbf23abbf58f946": {"label": "Pendle Router V4",            "category": "defi"},

    # ── MetaMask ──────────────────────────────────────────────────
    "0x881d40237659c251811cec9c364ef91dc08d300c": {"label": "MetaMask Swap Router",         "category": "defi"},

    # ── OpenSea ───────────────────────────────────────────────────
    "0x00000000006c3852cbef3e08e8df289169ede581": {"label": "OpenSea Seaport 1.1",          "category": "defi"},
    "0x00000000000001ad428e4906ae43d8f9852d0dd6": {"label": "OpenSea Seaport 1.4",          "category": "defi"},
    "0x7f268357a8c2552623316e2562d90e642bb538e5": {"label": "OpenSea Wyvern Exchange V2",   "category": "defi"},

    # ── Manifold ──────────────────────────────────────────────────
    "0xe7d3982e214f9dfd53d23a7f72851a7044072250": {"label": "Manifold NFT Contract",        "category": "defi"},

    # ── Webaverse ─────────────────────────────────────────────────
    "0x543d43f390b7d681513045e8a85707438c463d80": {"label": "Webaverse Genesis Pass NFT",   "category": "defi"},

    # ── Tokens (WETH / Stablecoins) ───────────────────────────────
    "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": {"label": "WETH",                        "category": "defi"},
    "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": {"label": "USDC",                        "category": "defi"},
    "0xdac17f958d2ee523a2206206994597c13d831ec7": {"label": "USDT",                        "category": "defi"},
    "0x6b175474e89094c44da98b954eedeac495271d0f": {"label": "DAI",                         "category": "defi"},

    # ── Bridges ───────────────────────────────────────────────────
    "0x40ec5b33f54e0e8a33a975908c5ba1c14e5bbbdf": {"label": "Polygon Bridge",              "category": "bridge"},
    "0x99c9fc46f92e8a1c0dec1b1747d010903e884be1": {"label": "Optimism Bridge",             "category": "bridge"},
    "0x3154cf16ccdb4c6d922629664174b904d80f2c35": {"label": "Base Bridge",                 "category": "bridge"},
    "0x5e809a85aa182a9921edd10a4163745bb3e36284": {"label": "Owlto Finance Bridge 2",      "category": "bridge"},
    "0x13b432914a996b0a48695df9b2d701eda45ff264": {"label": "Owlto Finance Bridge 1",      "category": "bridge"},
    "0x1231deb6f5749ef6ce6943a275a1d3e7486f4eae": {"label": "LiFi Diamond",                "category": "bridge"},
    "0x9af1298993dc1f397f8b6df2d5f7c742b2c13e19": {"label": "Stargate Bridge",             "category": "bridge"},
    "0x8731d54e9d02c286767d56ac03e8037c07e01e98": {"label": "Stargate Router",             "category": "bridge"},
    "0x150f94b44927f078737562f0fcf3c95c01cc2376": {"label": "Stargate Finance ETH Router 2","category": "bridge"},
    "0xd31a59c85ae9d8edefec411d448f90841571b89c": {"label": "Wormhole Bridge",             "category": "bridge"},
    "0x3ee18b2214aff97000d974cf647e7c347e8fa585": {"label": "Wormhole Token Bridge",       "category": "bridge"},
    "0xf70da97812cb96acdf810712aa562db8dfa3dbef": {"label": "Relay Solver",                "category": "bridge"},
    "0x5427fefa711eff984124bfbb1ab6fbf5e3da1820": {"label": "Celer cBridge V2",            "category": "bridge"},
    "0x32400084c286cf3e17e7b677ea9583e60a000324": {"label": "zkSync Era Diamond Proxy",    "category": "bridge"},
    "0x3a23f943181408eac424116af7b7790c94cb97a5": {"label": "Socket Gateway",              "category": "bridge"},

    # ── High Risk / Sanctioned ────────────────────────────────────
    "0xd90e2f925da726b50c4ed8d0fb90ad053324f31b": {"label": "Tornado Cash Router",         "category": "mixer"},
    "0x12d66f87a04a9e220c9d1f4b94f4b05ff3ef51f0": {"label": "Tornado Cash 1 ETH",          "category": "mixer"},
    "0x47ce0c6ed5b0ce3d3a51fdb1c52dc66a7c3c2936": {"label": "Tornado Cash 10 ETH",         "category": "mixer"},
    "0x910cbd523d972eb0a6f4cae4618ad62622b39dbf": {"label": "Tornado Cash 100 ETH",        "category": "mixer"},

    # ── Railgun (ZK privacy protocol — Tornado Cash alternative) ─  # NEW: Feature1
    "0xfa7093cdd9ee6932b4eb2c9e1cde7ce00b1fa4b9": {"label": "Railgun Smart Wallet",        "category": "mixer"},  # NEW: Feature1
    "0x0355b7b8cb128fa5692729ab3aaa199c1753f726": {"label": "Railgun RelayAdapt",           "category": "mixer"},  # NEW: Feature1
    "0x76e8c2e4e3470940c74902f15814c2361730076e": {"label": "Railgun Deployer",             "category": "mixer"},  # NEW: Feature1

    # ── Aztec Connect (ZK rollup — deprecated 2024) ───────────────  # NEW: Feature1
    "0xff1f2b4adb9df6fc8eafecdcbf96a2b351680455": {"label": "Aztec Connect RollupProcessor", "category": "mixer"},  # NEW: Feature1

    # ── Umbra Protocol (stealth address payments) ─────────────────  # NEW: Feature1
    "0xfb2dc580eed955b528407b4d36ffafe3da685401": {"label": "Umbra Stealth Payment",        "category": "mixer"},  # NEW: Feature1
    "0x1ba6131349f28d88e04439c18d35f7935f11116f": {"label": "Umbra Stealth Key Registry",    "category": "mixer"},  # NEW: Feature1

    # ── Privacy Pools (Vitalik-endorsed ZK privacy) ───────────────  # NEW: Feature1
    "0x6818809eefce719e480a7526d76bd3e561526b46": {"label": "Privacy Pools Entrypoint",    "category": "mixer"},  # NEW: Feature1
    "0xf241d57c6debae225c0f2e6ea1529373c9a9c9fb": {"label": "Privacy Pools: deposit contract", "category": "mixer"},  # NEW: Feature1

    # ── John Daghita (Lick) Investigation ────────────────────────────
    "0xc7a253fd3c61cf69d043e6184c107df4e29475b5": {"label": "USG Bitfinex Seizure Address",        "category": "high_risk"},
    "0x8924b17fd7512953949de703a7c97484e66e0bec": {"label": "John Daghita Wallet 1",               "category": "high_risk"},
    "0x8924c9f36cb96956649a947aa7ec5e036bd40bec": {"label": "John Daghita Wallet 2",               "category": "high_risk"},
    "0xc9e6e51c7da9ff1198fdc5b3369efeda9b19c34c": {"label": "Layering Wallet — USG Feeder",        "category": "high_risk"},
    "0xe0f7a45a491d53f9361d35b4ef9908986d3b37b7": {"label": "MEXC Feeder — Fake_Phishing1738314",  "category": "high_risk"},
    
    # ── Sigma investigation ────────────────────────────
    "0xf7cffc27732a5c9c4e2d592f3e33435f8ddb019a": {"label": "Sigma Drain Wallet — 0xUnihax0r", "category": "high_risk"},
    "0x62ace10c7f2aa0e9b5a8e09cbf5d18d0f8a1ee8a": {"label": "Sigma Operator Hub", "category": "high_risk"},
    "0x8f10b468b06c6fd214b65f87778827f7d113f996": {"label": "Sigma Drainer Contract", "category": "high_risk"},
    "0xb25750fa55b302c9a3997f64d24c0b14afdd3165": {"label": "Sigma.win Fee Collector", "category": "high_risk"},
    "0x9baf69e38c079a911d9d6d606213247ab34e92ae": {"label": "Known Phishing Cluster", "category": "high_risk"},

    # NOTE: The privacy-protocol addresses (Railgun, Aztec, Umbra, Privacy
    # Pools) are defined once in the Feature1 block above. The former
    # duplicate "Privacy Protocols (Task 1)" block was removed (audit Low #4).
}

# ── Supplement labels from Dune risk seed ─────────────────────────  # NEW: RiskLabelSupplement
# Loaded from known_labels_supplement.json (written by
# scripts/seed_risk_labels.py). Hardcoded entries above take priority.
import json as _json  # NEW: RiskLabelSupplement
import os as _os  # NEW: RiskLabelSupplement

_supplement_path = _os.path.join(  # NEW: RiskLabelSupplement
    _os.path.dirname(_os.path.abspath(__file__)),
    'known_labels_supplement.json'
)
if _os.path.exists(_supplement_path):  # NEW: RiskLabelSupplement
    try:
        with open(_supplement_path) as _f:
            _supplement = _json.load(_f)
        # Only add addresses not already in KNOWN_LABELS
        # (hardcoded entries take priority)
        for _addr, _data in _supplement.items():
            if _addr.lower() not in KNOWN_LABELS:
                KNOWN_LABELS[_addr.lower()] = _data
        print(f"[KNOWN_LABELS] Loaded {len(_supplement)} "
              f"supplement labels from known_labels_supplement.json")
    except Exception as _e:
        print(f"[KNOWN_LABELS] Warning: could not load supplement: {_e}")


def get_known_label(
    address: str,
    chain: str = "ethereum",
    labels: dict = None,
) -> dict:  # NEW: ChainAwareSupplementLookup
    """Return a static/supplement label only for its recorded chain."""  # NEW: ChainAwareSupplementLookup
    _address = address.lower().strip()  # NEW: ChainAwareSupplementLookup
    _chain = (chain or "ethereum").strip().lower()  # NEW: ChainAwareSupplementLookup
    _key = _address if _chain == "ethereum" else f"{_chain}:{_address}"  # NEW: ChainAwareSupplementLookup
    _labels = labels if labels is not None else KNOWN_LABELS  # NEW: ChainAwareSupplementLookup
    return _labels.get(_key, {})  # NEW: ChainAwareSupplementLookup


def get_known_labels_for_chain(  # NEW: ChainAwareLayer1Labels
    chain: str = "ethereum",  # NEW: ChainAwareLayer1Labels
    labels: dict = None,  # NEW: ChainAwareLayer1Labels
) -> dict:  # NEW: ChainAwareLayer1Labels
    """Return only labels explicitly scoped to the requested chain."""  # NEW: ChainAwareLayer1Labels
    _chain = (chain or "ethereum").strip().lower()  # NEW: ChainAwareLayer1Labels
    _labels = labels if labels is not None else KNOWN_LABELS  # NEW: ChainAwareLayer1Labels
    _prefix = f"{_chain}:"  # NEW: ChainAwareLayer1Labels
    chain_labels = {}  # NEW: ChainAwareLayer1Labels
    for key, value in _labels.items():  # NEW: ChainAwareLayer1Labels
        normalized_key = key.lower()  # NEW: ChainAwareLayer1Labels
        if _chain == "ethereum" and ":" not in normalized_key:  # NEW: ChainAwareLayer1Labels
            chain_labels[normalized_key] = value  # NEW: ChainAwareLayer1Labels
        elif _chain != "ethereum" and normalized_key.startswith(_prefix):  # NEW: ChainAwareLayer1Labels
            chain_labels[normalized_key[len(_prefix):]] = value  # NEW: ChainAwareLayer1Labels
    return chain_labels  # NEW: ChainAwareLayer1Labels


KNOWN_SELECTORS = {
    "0xa9059cbb": "transfer(address,uint256)",
    "0x23b872dd": "transferFrom(address,address,uint256)",
    "0x095ea7b3": "approve(address,uint256)",
    "0x7ff36ab5": "swapExactETHForTokens — Uniswap V2",
    "0x38ed1739": "swapExactTokensForTokens — Uniswap V2",
    "0x5c11d795": "swapExactTokensForTokensSupportingFeeOnTransfer",
    "0x18cbafe5": "swapExactTokensForETH — Uniswap V2",
    "0x414bf389": "exactInputSingle — Uniswap V3",
    "0xac9650d8": "multicall — Uniswap V3",
}

# ─────────────────────────────────────────────────────────────────
# BRIDGE CONTRACTS — Stage 1: Detection Only
#
# Each entry maps a bridge deposit contract address to metadata:
#   name        : human-readable label
#   destination : destination chain (or "multi" if user-specified)
#   match_method: how to correlate on destination chain (Stage 2/3)
#
# Ethereum-side deposit contracts only.
# Add destination-chain equivalents under their own chain key
# as Stage 2 and 3 are built out.
# ─────────────────────────────────────────────────────────────────

# NOTE: Bridge addresses intentionally appear in both KNOWN_LABELS
# (category="bridge") and BRIDGE_CONTRACTS.
#
# They serve different roles:
#   KNOWN_LABELS      → used by NodeClassifier to HALT BFS expansion
#                       so the tracer does not recurse into bridge contracts
#   BRIDGE_CONTRACTS  → used by BridgeDetector to DETECT and record
#                       bridge deposit events from a wallet's outgoing txs
#
# Do NOT deduplicate. Removing an address from KNOWN_LABELS would cause
# the tracer to recurse into the bridge contract's full transaction history.
# Removing it from BRIDGE_CONTRACTS would silently drop bridge detection.

BRIDGE_CONTRACTS = {
    "ethereum": {
        # ── Canonical Bridges (same-address delivery) ─────────────
        "0x4dbd4fc535ac27206064b68ffcf827b0a60bab3f": {
            "name":         "Arbitrum One: Delayed Inbox",
            "destination":  "arbitrum",
            "match_method": "same_address",
        },
        "0x8315177ab297ba92a06054ce80a67ed4dbd7ed3a": {
            "name":         "Arbitrum One: Bridge",
            "destination":  "arbitrum",
            "match_method": "same_address",
        },
        "0x99c9fc46f92e8a1c0dec1b1747d010903e884be1": {
            "name":         "Optimism Bridge",
            "destination":  "optimism",
            "match_method": "same_address",
        },
        "0x3154cf16ccdb4c6d922629664174b904d80f2c35": {
            "name":         "Base Bridge",
            "destination":  "base",
            "match_method": "same_address",
        },
        "0x40ec5b33f54e0e8a33a975908c5ba1c14e5bbbdf": {
            "name":         "Polygon Bridge",
            "destination":  "polygon",
            "match_method": "same_address",
        },
        "0x32400084c286cf3e17e7b677ea9583e60a000324": {
            "name":         "zkSync Era Diamond Proxy",
            "destination":  "zksync",
            "match_method": "same_address",
        },

        # ── Third-Party Bridges (amount+timing correlation) ───────
        "0x8731d54e9d02c286767d56ac03e8037c07e01e98": {
            "name":         "Stargate Router",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x150f94b44927f078737562f0fcf3c95c01cc2376": {
            "name":         "Stargate Finance ETH Router 2",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x5427fefa711eff984124bfbb1ab6fbf5e3da1820": {
            "name":         "Celer cBridge V2",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x3ee18b2214aff97000d974cf647e7c347e8fa585": {
            "name":         "Wormhole Token Bridge",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x1231deb6f5749ef6ce6943a275a1d3e7486f4eae": {
            "name":         "LiFi Diamond",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x3a23f943181408eac424116af7b7790c94cb97a5": {
            "name":         "Socket Gateway",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0xf70da97812cb96acdf810712aa562db8dfa3dbef": {
            "name":         "Relay Solver",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x13b432914a996b0a48695df9b2d701eda45ff264": {
            "name":         "Owlto Finance Bridge 1",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
        "0x5e809a85aa182a9921edd10a4163745bb3e36284": {
            "name":         "Owlto Finance Bridge 2",
            "destination":  "multi",
            "match_method": "amount_timing",
        },
    }
}


# ─────────────────────────────────────────────────────────────────
# CROSS-CHAIN BRIDGE DETECTOR — Stage 1
# Scans a normalised transaction DataFrame and returns all
# bridge deposit events found, with full investigative context.
# ─────────────────────────────────────────────────────────────────

class BridgeDetector:
    """
    Stage 1 — Detection only.
    Identifies bridge deposits in a wallet's transaction history.
    Reports what bridge was used, how much, when, and to which chain.
    No cross-chain querying — that is Stage 2 and 3.
    """

    def __init__(self, source_chain: str = "ethereum"):
        self.source_chain   = source_chain
        self.bridge_map     = BRIDGE_CONTRACTS.get(source_chain, {})
        # flat set of all bridge addresses for fast lookup
        self._bridge_addrs  = set(self.bridge_map.keys())

    def detect(
        self,
        df:              pd.DataFrame,
        wallet_address:  str,
        received_after:  pd.Timestamp = None,
        received_amount: float        = None,
        amount_tolerance: float       = 0.5,
    ) -> pd.DataFrame:
        """
        Scan a normalised normal_txs DataFrame for bridge deposits.

        Parameters
        ----------
        df               : output of DataNormalizer.normal_txs()
        wallet_address   : the wallet being investigated (lowercase)
        received_after   : only flag bridge txs that occurred AFTER this
                           timestamp — filters out unrelated historical
                           bridge activity from high-volume wallets
        received_amount  : only flag bridge txs whose amount is within
                           amount_tolerance of this value — filters out
                           bridge txs unrelated to the traced funds
        amount_tolerance : fraction of received_amount allowed as
                           deviation (default 0.5 = 50%)

        Returns
        -------
        DataFrame with one row per bridge deposit event, columns:
            tx_hash, timestamp, wallet, bridge_contract, bridge_name,
            destination_chain, match_method, amount_eth, source_chain,
            received_after, received_amount, notes
        """
        if df.empty:
            return pd.DataFrame()

        addr    = wallet_address.lower()
        events  = []

        # Only look at outgoing, successful, native-ETH bridge calls
        outgoing = _successful_transfer_rows(df)
        outgoing = outgoing[
            (outgoing["direction"] == "out") &
            (outgoing["value_eth"] > 0)  # token-only bridge calls have value=0 — skip
        ]

        # Filter 1 — only activity AFTER the relevant inflow from parent
        # Eliminates unrelated historical bridge activity on busy wallets
        if received_after is not None:
            outgoing = outgoing[outgoing["timeStamp"] >= received_after]

        # Filter 2 — only amounts plausibly related to what was received
        # Eliminates large unrelated bridge txs on wallets like zachxbt
        if received_amount is not None and received_amount > 0:
            lower    = received_amount * (1 - amount_tolerance)
            upper    = received_amount * (1 + amount_tolerance)
            outgoing = outgoing[
                (outgoing["value_eth"] >= lower) &
                (outgoing["value_eth"] <= upper)
            ]

        for _, tx in outgoing.iterrows():
            to_addr = tx.get("to", "").lower()
            if to_addr not in self._bridge_addrs:
                continue

            bridge_info = self.bridge_map[to_addr]
            destination = bridge_info["destination"]

            # Build human-readable notes
            if destination == "multi":
                dest_str = "destination chain user-specified"
            else:
                dest_str = destination.upper()

            notes = (
                f"Funds left {self.source_chain.upper()} via "
                f"{bridge_info['name']} → {dest_str}. "
                f"Continue trace on {dest_str} for address {addr}."
                if destination != "multi"
                else
                f"Funds left {self.source_chain.upper()} via "
                f"{bridge_info['name']} → {dest_str}. "
                f"Check bridge UI or tx input data to confirm destination chain."
            )

            events.append({
                "tx_hash":           tx["hash"],
                "timestamp":         tx["timeStamp"],
                "wallet":            addr,
                "bridge_contract":   to_addr,
                "bridge_name":       bridge_info["name"],
                "destination_chain": destination,
                "match_method":      bridge_info["match_method"],
                "event_type":        bridge_info["match_method"],  # NEW: Feature5 — alias for correlate_third_party()
                "amount_eth":        tx["value_eth"],
                "source_chain":      self.source_chain,
                "received_after":    str(received_after)   if received_after   is not None else "N/A",
                "received_amount":   f"{received_amount:.5f}" if received_amount is not None else "N/A",
                "notes":             notes,
            })

        if not events:
            return pd.DataFrame()

        return (
            pd.DataFrame(events)
            .sort_values("timestamp")
            .reset_index(drop=True)
        )

    def correlate_third_party(  # NEW: Feature5
        self,  # NEW: Feature5
        bridge_df: pd.DataFrame,  # NEW: Feature5
        etherscan_clients: dict,  # NEW: Feature5  {chain_name: EtherscanClient}
        time_window_hours: int = 4,  # NEW: Feature5
        amount_tolerance: float = 0.15,  # NEW: Feature5
    ) -> pd.DataFrame:  # NEW: Feature5
        """Stage 3 bridge correlation: match amount_timing events to destination-chain inbound txs.  # NEW: Feature5

        Adds columns: correlated (bool), dest_tx_hash, dest_timestamp,  # NEW: Feature5
        dest_amount, dest_chain_confirmed.  Only queries chains in  # NEW: Feature5
        ETHERSCAN_ALLOWED_CHAINS; sets dest_chain_confirmed='unsupported_on_free_plan'  # NEW: Feature5
        for all others.  # NEW: Feature5
        """  # NEW: Feature5
        if bridge_df.empty:  # NEW: Feature5
            return bridge_df  # NEW: Feature5

        df = bridge_df.copy()  # NEW: Feature5
        # Initialise new columns  # NEW: Feature5
        df["correlated"]          = False  # NEW: Feature5
        df["dest_tx_hash"]        = None  # NEW: Feature5
        df["dest_timestamp"]      = None  # NEW: Feature5
        df["dest_amount"]         = None  # NEW: Feature5
        df["dest_chain_confirmed"] = None  # NEW: Feature5

        at_mask = df["event_type"] == "amount_timing"  # NEW: Feature5
        if not at_mask.any():  # NEW: Feature5
            return df  # NEW: Feature5

        for idx, row in df[at_mask].iterrows():  # NEW: Feature5
            dest_chain = str(row.get("destination_chain", "")).lower()  # NEW: Feature5
            wallet     = str(row.get("wallet", ""))  # NEW: Feature5
            amount_eth = float(row.get("amount_eth", 0) or 0)  # NEW: Feature5
            timestamp  = row.get("timestamp")  # NEW: Feature5

            if dest_chain not in ETHERSCAN_ALLOWED_CHAINS:  # NEW: Feature5
                df.at[idx, "dest_chain_confirmed"] = "unsupported_on_free_plan"  # NEW: Feature5
                print(f"  [bridge-correlate] {dest_chain} not in allowed chains — skipping")  # NEW: Feature5
                continue  # NEW: Feature5

            client = etherscan_clients.get(dest_chain)  # NEW: Feature5
            if client is None:  # NEW: Feature5
                df.at[idx, "dest_chain_confirmed"] = "no_client_available"  # NEW: Feature5
                continue  # NEW: Feature5

            try:  # NEW: Feature5
                ts = pd.Timestamp(timestamp) if not isinstance(timestamp, pd.Timestamp) else timestamp  # NEW: Feature5
                start_ts = int((ts - pd.Timedelta(minutes=30)).timestamp())  # NEW: Feature5
                end_ts   = int((ts + pd.Timedelta(hours=time_window_hours)).timestamp())  # NEW: Feature5

                raw_dest = client.get_normal_transactions(wallet, start_block=0)  # BUG FIX: Feature5 — returns list[dict]
                if not raw_dest:  # BUG FIX: Feature5
                    df.at[idx, "dest_chain_confirmed"] = "no_inbound_txs_found"  # BUG FIX: Feature5
                    continue  # BUG FIX: Feature5
                dest_txs = pd.DataFrame(raw_dest)  # BUG FIX: Feature5 — convert list to DataFrame
                if dest_txs.empty:  # BUG FIX: Feature5
                    df.at[idx, "dest_chain_confirmed"] = "no_inbound_txs_found"  # BUG FIX: Feature5
                    continue  # BUG FIX: Feature5

                # Filter to inbound txs within the time window  # NEW: Feature5
                inbound = dest_txs[  # NEW: Feature5
                    (dest_txs["to"].str.lower() == wallet.lower()) &  # NEW: Feature5
                    (dest_txs["timeStamp"].astype(int) >= start_ts) &  # NEW: Feature5
                    (dest_txs["timeStamp"].astype(int) <= end_ts)  # NEW: Feature5
                ].copy()  # NEW: Feature5

                if inbound.empty:  # NEW: Feature5
                    df.at[idx, "dest_chain_confirmed"] = "no_matching_inbound"  # NEW: Feature5
                    continue  # NEW: Feature5

                # Amount-match within tolerance  # NEW: Feature5
                inbound["value_eth"] = inbound["value"].astype(float) / 1e18  # NEW: Feature5
                if amount_eth > 0:  # NEW: Feature5
                    inbound["_delta"] = (inbound["value_eth"] - amount_eth).abs() / amount_eth  # NEW: Feature5
                    matched = inbound[inbound["_delta"] <= amount_tolerance]  # NEW: Feature5
                else:  # NEW: Feature5
                    matched = inbound  # NEW: Feature5

                if not matched.empty:  # NEW: Feature5
                    best = matched.sort_values("_delta").iloc[0] if "_delta" in matched.columns else matched.iloc[0]  # NEW: Feature5
                    df.at[idx, "correlated"]          = True  # NEW: Feature5
                    df.at[idx, "dest_tx_hash"]        = best.get("hash", "")  # NEW: Feature5
                    df.at[idx, "dest_timestamp"]      = pd.to_datetime(int(best["timeStamp"]), unit="s", utc=True)  # NEW: Feature5
                    df.at[idx, "dest_amount"]         = best.get("value_eth", best.get("value_eth", None))  # NEW: Feature5
                    df.at[idx, "dest_chain_confirmed"] = dest_chain  # NEW: Feature5
                else:  # NEW: Feature5
                    df.at[idx, "dest_chain_confirmed"] = "amount_mismatch"  # NEW: Feature5

            except Exception as e:  # NEW: Feature5
                print(f"  [bridge-correlate] Error querying {dest_chain}: {e}")  # NEW: Feature5
                df.at[idx, "dest_chain_confirmed"] = f"error: {e}"  # NEW: Feature5

        return df  # NEW: Feature5

    def print_report(self, bridge_df: pd.DataFrame, token: str = "ETH"):
        """Print a formatted bridge detection report."""
        if bridge_df.empty:
            print("  ✅ No cross-chain bridge deposits detected.")
            return

        total_eth    = bridge_df["amount_eth"].sum()
        unique_chains = bridge_df["destination_chain"].nunique()

        print(f"  Bridge deposits found : {len(bridge_df)}")
        print(f"  Total {token} bridged     : {total_eth:.5f}")
        print(f"  Destination chains    : {unique_chains}")
        print()

        for _, row in bridge_df.iterrows():
            dest = row["destination_chain"].upper() if row["destination_chain"] != "multi" \
                   else "MULTI-CHAIN"
            print(f"  🌉 {row['timestamp'].strftime('%Y-%m-%d %H:%M UTC') if hasattr(row['timestamp'], 'strftime') else str(row['timestamp'])[:16]}")
            print(f"     Bridge   : {row['bridge_name']}")
            print(f"     Amount   : {row['amount_eth']:.5f} {token}")
            print(f"     To Chain : {dest}")
            print(f"     Method   : {row['match_method']}")
            print(f"     Tx Hash  : {row['tx_hash']}")
            print(f"     Note     : {row['notes']}")
            print()


# ─────────────────────────────────────────────────────────────────
# ETHERSCAN CLIENT
# ─────────────────────────────────────────────────────────────────

class EtherscanHistoryFetchError(RuntimeError):
    # NEW: BalanceSheetFetchCompleteness
    def __init__(self, message: str, status: str = "failed"):
        super().__init__(message)
        self.status = status


class EtherscanClient:
    """
    Multi-chain Etherscan API client with rate limiting and pagination.
    Checkpoints save to py_analysis/checkpoints/ subfolder.
    """

    def __init__(self, api_key: str = None, rate_limit: float = 0.25,
                 chain: str = "ethereum"):
        self.api_key    = api_key or os.getenv("ETHERSCAN_API_KEY")
        self.rate_limit = rate_limit
        self._last_req  = 0.0

        if chain not in CHAIN_CONFIG:
            raise ValueError(f"Unknown chain '{chain}'. "
                             f"Supported: {list(CHAIN_CONFIG.keys())}")
        self.chain_cfg  = CHAIN_CONFIG[chain]
        self.BASE_URL   = ETHERSCAN_V2_URL
        self.chain_id   = self.chain_cfg["chain_id"]
        self.chain_name = chain

        if not self.api_key:
            raise ValueError("ETHERSCAN_API_KEY not set in environment.")

        os.makedirs(_CHECKPOINT_DIR, exist_ok=True)

    def _wait(self, min_interval: float | None = None):
        elapsed = time.time() - self._last_req
        interval = max(self.rate_limit, min_interval or 0.0)
        if elapsed < interval:
            time.sleep(interval - elapsed)
        self._last_req = time.time()

    # NEW: BalanceSheetFetchCompleteness
    def _paginate_with_completeness(
        self,
        base_params: dict,
        max_records: int = 0,
        page_size: int = 1000,
        end_block: int | None = None,
    ) -> tuple[list[dict], ProviderState]:
        if page_size <= 0 or page_size > 10000:
            raise ValueError("page_size must be between 1 and 10000")
        if max_records < 0:
            raise ValueError("max_records cannot be negative")

        start_block = int(base_params.get("startblock", 0))
        if start_block < 0 or (end_block is not None and end_block < start_block):
            raise ValueError("block range must satisfy 0 <= start_block <= end_block")

        action = str(base_params.get("action", "txlist"))
        source = f"etherscan:{base_params.get('module', 'account')}/{action}"
        query_end_block = end_block if end_block is not None else 99_999_999
        rows = []
        fingerprints = set()
        page = 1
        completeness = "complete"
        warnings = []

        while True:
            offset = page_size
            if max_records:
                remaining = max_records - len(rows)
                if remaining <= 0:
                    completeness = "partial"
                    warnings.append("Local record cap reached before provider exhaustion.")
                    break
                offset = min(page_size, remaining)

            minimum_interval = max(
                float(getattr(self, "rate_limit", 0.0)),
                1 / 3,
            )
            elapsed = time.time() - float(getattr(self, "_last_req", 0.0))
            if elapsed < minimum_interval:
                time.sleep(minimum_interval - elapsed)
            self._last_req = time.time()

            params = {
                **base_params,
                "startblock": start_block,
                "endblock": query_end_block,
                "sort": "asc",
                "offset": offset,
                "page": page,
            }
            try:
                data = self._get(params)
            except Exception as exc:
                error_status = (
                    "rate_limited"
                    if "rate limit" in str(exc).lower()
                    else "failed"
                )
                raise EtherscanHistoryFetchError(
                    f"{source} request failed on page {page}: {exc}",
                    status=error_status,
                ) from exc

            if not isinstance(data, dict) or not {
                "status", "message", "result"
            }.issubset(data):
                raise EtherscanHistoryFetchError(
                    f"{source} returned a malformed response on page {page}."
                )

            status = str(data["status"])
            message = str(data["message"] or "")
            result = data["result"]
            response_text = f"{message} {result}".lower()
            no_transactions = "no transactions found" in response_text

            if status == "0":
                if no_transactions:
                    break
                error_status = (
                    "rate_limited"
                    if "rate limit" in response_text
                    else "invalid_request"
                    if "invalid" in response_text
                    else "failed"
                )
                raise EtherscanHistoryFetchError(
                    f"{source} returned status 0: {message or result}",
                    status=error_status,
                )
            if status != "1" or (message and message.casefold() != "ok"):
                raise EtherscanHistoryFetchError(
                    f"{source} returned an unsuccessful status/message: "
                    f"{status}/{message}."
                )
            if not isinstance(result, list):
                raise EtherscanHistoryFetchError(
                    f"{source} returned a non-list result on page {page}."
                )
            if not result:
                break
            if any(not isinstance(row, dict) for row in result):
                raise EtherscanHistoryFetchError(
                    f"{source} returned a non-object record on page {page}."
                )

            added = 0
            for row in result:
                fingerprint = json.dumps(
                    row, sort_keys=True, separators=(",", ":"), default=str
                )
                if fingerprint in fingerprints:
                    continue
                fingerprints.add(fingerprint)
                rows.append(row)
                added += 1
                if max_records and len(rows) >= max_records:
                    break

            if added == 0:
                raise EtherscanHistoryFetchError(
                    f"{source} returned no new records on page {page}."
                )
            if max_records and len(rows) >= max_records:
                completeness = "partial"
                warnings.append("Local record cap reached before provider exhaustion.")
                break
            if len(result) < offset:
                break
            page += 1

        if end_block is None:
            completeness = "partial"
            warnings.append(
                "No fixed end block was recorded for this history request."
            )

        state = ProviderState(
            status="available" if rows else "empty",
            provider="etherscan",
            retrieved_at=datetime.now(timezone.utc),
            warnings=warnings,
            source=source,
            start_block=start_block,
            end_block=end_block,
            record_count=len(rows),
            completeness=completeness,
            provider_completeness_verified=False,
        )
        return rows, state

    # NEW: BalanceSheetFetchCompleteness
    def _get_history_with_state(
        self,
        address: str,
        action: str,
        start_block: int = 0,
        max_records: int = 0,
        end_block: int | None = None,
    ) -> tuple[list[dict], ProviderState]:
        params = {
            "module": "account",
            "action": action,
            "address": address,
            "startblock": start_block,
        }
        source = f"etherscan:account/{action}"
        try:
            return self._paginate_with_completeness(
                params, max_records=max_records, end_block=end_block
            )
        except EtherscanHistoryFetchError as exc:
            state = ProviderState(
                status=exc.status,
                provider="etherscan",
                retrieved_at=datetime.now(timezone.utc),
                error={"message": str(exc)},
                source=source,
                start_block=start_block,
                end_block=end_block,
                completeness="unavailable",
                provider_completeness_verified=False,
            )
            print(f"  [!!] {source} unavailable: {exc}")
            return [], state

    # NEW: BalanceSheetFetchCompleteness
    def get_normal_transactions_with_state(
        self, address: str, start_block: int = 0,
        max_records: int = 0, end_block: int | None = None,
    ) -> tuple[list[dict], ProviderState]:
        return self._get_history_with_state(
            address, "txlist", start_block, max_records, end_block
        )

    # NEW: BalanceSheetFetchCompleteness
    def get_internal_transactions_with_state(
        self, address: str, start_block: int = 0,
        max_records: int = 0, end_block: int | None = None,
    ) -> tuple[list[dict], ProviderState]:
        return self._get_history_with_state(
            address, "txlistinternal", start_block, max_records, end_block
        )

    # Etherscan server-side error messages that are transient and safe to retry
    _RETRYABLE_ERRORS = (
        "unexpected error",
        "timeout",
        "server too busy",
        "try again later",
        "please try again",
        "internal server error",
        "gateway timeout",
    )

    def _get(self, params: dict, retries: int = 5) -> dict:
        self._wait()
        params["apikey"]  = self.api_key
        params["chainid"] = self.chain_id

        for attempt in range(retries):
            try:
                resp = requests.get(self.BASE_URL, params=params, timeout=60)
                resp.raise_for_status()
                data = resp.json()

                result  = data.get("result", [])
                status  = data.get("status", "0")
                message = str(data.get("message", "")).lower()
                result_str = str(result).lower() if result else ""

                if status == "0" and "No transactions found" not in str(result):
                    # ── Rate limit — wait and retry ───────────────
                    if "Max rate limit" in str(result):
                        wait = 2 * (attempt + 1)
                        print(f"  [!!] Rate limit hit — waiting {wait}s...")
                        time.sleep(wait)
                        continue

                    # ── Transient server error — retry with backoff
                    is_retryable = any(
                        kw in message or kw in result_str
                        for kw in self._RETRYABLE_ERRORS
                    )
                    if is_retryable:
                        wait = 5 * (attempt + 1)
                        print(f"  [!!] Etherscan server error on attempt "
                              f"{attempt+1}/{retries} — retrying in {wait}s...")
                        time.sleep(wait)
                        continue

                    # ── Hard API error — raise immediately ────────
                    if result not in ([], "", None):
                        raise RuntimeError(f"API error: {data.get('message')} — {result}")

                return data

            except requests.exceptions.ReadTimeout:
                wait = 5 * (attempt + 1)
                print(f"  [!!] Read timeout on attempt {attempt+1}/{retries} — "
                      f"retrying in {wait}s...")
                time.sleep(wait)

            except requests.exceptions.RequestException as e:
                raise ConnectionError(f"Request failed: {e}")

        raise ConnectionError(f"Request failed after {retries} retries")

    def get_token_balance_with_state(
        self,
        address: str,
        contract_address: str,
        tag: str = "latest",
    ) -> dict:
        """Fetch one ERC-20 raw balance; failures never become a zero balance."""
        retrieved_at = datetime.now(timezone.utc).isoformat()
        try:
            self._wait(
                min_interval=max(
                    self.rate_limit,
                    getattr(self, "TRACE_MIN_REQUEST_INTERVAL", 1 / 3),
                )
            )
            response = self._get({
                "module": "account",
                "action": "tokenbalance",
                "address": address.lower(),
                "contractaddress": contract_address.lower(),
                "tag": tag,
            })
        except (ConnectionError, RuntimeError, requests.RequestException) as exc:
            return {
                "status": "failed",
                "balance_raw": None,
                "error": str(exc),
                "source": "etherscan:account/tokenbalance",
                "retrieved_at": retrieved_at,
                "tag": tag,
            }

        result = response.get("result") if isinstance(response, dict) else None
        if (
            isinstance(response, dict)
            and str(response.get("status")) == "1"
            and isinstance(result, str)
            and result.isdigit()
        ):
            return {
                "status": "available",
                "balance_raw": str(int(result)),
                "error": None,
                "source": "etherscan:account/tokenbalance",
                "retrieved_at": retrieved_at,
                "tag": tag,
            }
        return {
            "status": "failed",
            "balance_raw": None,
            "error": (
                str(response.get("result") or response.get("message") or
                    "Malformed tokenbalance response.")
                if isinstance(response, dict)
                else "Malformed tokenbalance response."
            ),
            "source": "etherscan:account/tokenbalance",
            "retrieved_at": retrieved_at,
            "tag": tag,
        }

    def _paginate(self, base_params: dict, max_records: int = 0) -> list[dict]:
        """
        Paginate through Etherscan results page by page.

        Parameters
        ----------
        base_params  : Etherscan API parameters (module, action, address, etc.)
        max_records  : Hard stop after this many records. 0 = unlimited.
                       Use in BFS context to prevent runaway fetches on
                       high-volume wallets that slip past the probe check.
        """
        all_results     = []
        current_start   = base_params.get("startblock", 0)
        last_block_seen = -1

        while True:
            params = {**base_params, "startblock": current_start,
                      "endblock": 99999999, "sort": "asc", "offset": 10000, "page": 1}

            data  = self._get(params)
            batch = data.get("result", [])

            if not batch or not isinstance(batch, list):
                print(f"  Done. Total: {len(all_results):,} records.")
                break

            all_results.extend(batch)
            print(f"    Fetched {len(all_results):,} records so far...")

            checkpoint_path = os.path.join(
                _CHECKPOINT_DIR,
                f"checkpoint_{len(all_results)}.csv"
            )
            pd.DataFrame(all_results).to_csv(checkpoint_path, index=False)
            print(f"    [>>] Checkpoint saved → checkpoints/checkpoint_{len(all_results)}.csv")

            # ── Circuit breaker ───────────────────────────────────
            if max_records > 0 and len(all_results) >= max_records:
                print(f"  [!!] Record limit ({max_records:,}) reached — "
                      f"stopping fetch. Use wallet_investigator.py for full data.")
                break

            if len(batch) < 10000:
                print(f"  Done. Total: {len(all_results):,} records.")
                break

            last_block = int(batch[-1]["blockNumber"])

            if last_block == last_block_seen:
                print(f"  [>>] All remaining txs in block {last_block} — pagination complete.")
                print(f"  Done. Total: {len(all_results):,} records.")
                break

            last_block_seen = last_block
            all_results     = [r for r in all_results if int(r["blockNumber"]) < last_block]
            current_start   = last_block

        return all_results

    # NEW: TracePagePagination — keep the established block-cursor paginator
    # unchanged; tracing uses Etherscan's documented page/offset parameters.
    TRACE_PAGE_SIZE = 1_000
    TRACE_MIN_REQUEST_INTERVAL = 1 / 3
    TRACE_MAX_BLOCK = 99_999_999

    def _paginate_by_page(self, base_params: dict, max_records: int = 0,
                          page_size: int = TRACE_PAGE_SIZE,
                          end_block: int = TRACE_MAX_BLOCK) -> list[dict]:
        """Fetch trace records using explicit page numbers and bounded pages."""
        if page_size <= 0:
            raise ValueError("page_size must be greater than zero")
        if max_records < 0:
            raise ValueError("max_records cannot be negative")
        start_block = int(base_params.get("startblock", 0))
        if start_block < 0 or end_block < start_block:
            raise ValueError("block range must satisfy 0 <= start_block <= end_block")

        all_results = []
        seen_records = set()
        page = 1

        while True:
            offset = page_size
            if max_records > 0:
                remaining = max_records - len(all_results)
                if remaining <= 0:
                    break
                offset = min(page_size, remaining)

            min_interval = max(self.rate_limit, self.TRACE_MIN_REQUEST_INTERVAL)
            elapsed = time.time() - self._last_req
            if elapsed < min_interval:
                time.sleep(min_interval - elapsed)

            params = {
                **base_params,
                "endblock": end_block,
                "sort": "asc",
                "offset": offset,
                "page": page,
            }
            data = self._get(params)
            if not isinstance(data, dict) or "result" not in data:
                raise RuntimeError(
                    f"Malformed Etherscan response on page {page}: "
                    "missing result field."
                )
            batch = data["result"]

            if batch == [] or (
                isinstance(batch, str) and "no transactions found" in batch.lower()
            ):
                break
            if not isinstance(batch, list):
                raise RuntimeError(
                    f"Unexpected Etherscan result type on page {page}: "
                    f"{type(batch).__name__}"
                )

            added = 0
            fallback_event_occurrences = {}
            for record in batch:
                if not isinstance(record, dict):
                    raise RuntimeError(
                        f"Unexpected Etherscan record type on page {page}: "
                        f"{type(record).__name__}"
                    )
                if base_params.get("action") == "tokentx":
                    tx_hash = str(record.get("hash") or "").lower()
                    log_index = record.get("logIndex")
                    if log_index not in (None, ""):
                        fingerprint = (
                            f"tokentx:{tx_hash}:{str(log_index).lower()}"
                        )
                    else:
                        identity = {
                            key: str(record.get(key) or "").lower()
                            for key in (
                                "blockNumber", "transactionIndex", "hash",
                                "contractAddress", "from", "to", "value",
                                "tokenDecimal",
                            )
                        }
                        base_fingerprint = json.dumps(
                            identity, sort_keys=True, separators=(",", ":")
                        )
                        ordinal = fallback_event_occurrences.get(
                            base_fingerprint, 0
                        )
                        fallback_event_occurrences[base_fingerprint] = ordinal + 1
                        fingerprint = (
                            f"tokentx:fallback:{base_fingerprint}:{ordinal}"
                        )
                else:
                    fingerprint = json.dumps(
                        record, sort_keys=True, separators=(",", ":"), default=str
                    )
                if fingerprint in seen_records:
                    continue
                seen_records.add(fingerprint)
                all_results.append(record)
                added += 1
                if max_records > 0 and len(all_results) >= max_records:
                    break

            if added == 0:
                raise RuntimeError(
                    f"Etherscan page {page} returned no new records; "
                    "stopping to avoid repeating a page indefinitely."
                )

            print(
                f"    Fetched {len(all_results):,} records through page {page}..."
            )
            if len(batch) < offset or (
                max_records > 0 and len(all_results) >= max_records
            ):
                break
            page += 1

        print(f"  Done. Total: {len(all_results):,} records.")
        if max_records > 0 and len(all_results) >= max_records:
            print(
                f"  [!!] Trace record limit ({max_records:,}) reached; "
                "additional records, if any, were not fetched."
            )
        return all_results

    def get_normal_transactions_paged(self, address: str, start_block: int = 0,
                                     max_records: int = 0,
                                     end_block: int = TRACE_MAX_BLOCK) -> list[dict]:
        """NEW: TracePagePagination — paginated normal transactions for tracing."""
        print(f"  [*] Fetching normal transactions from block {start_block:,}...")
        return self._paginate_by_page({
            "module": "account",
            "action": "txlist",
            "address": address,
            "startblock": start_block,
        }, max_records=max_records, end_block=end_block)

    def get_internal_transactions_paged(self, address: str, start_block: int = 0,
                                        max_records: int = 0,
                                        end_block: int = TRACE_MAX_BLOCK) -> list[dict]:
        """NEW: TracePagePagination — paginated internal transactions for tracing."""
        print("  [*] Fetching internal transactions...")
        return self._paginate_by_page({
            "module": "account",
            "action": "txlistinternal",
            "address": address,
            "startblock": start_block,
        }, max_records=max_records, end_block=end_block)

    def get_erc20_transfers_paged(self, address: str, start_block: int = 0,
                                  contract_address: str = None,
                                  max_records: int = 0,
                                  end_block: int = TRACE_MAX_BLOCK) -> list[dict]:
        """NEW: TracePagePagination — paginated ERC-20 transfers for tracing."""
        print("  [*] Fetching ERC-20 transfers...")
        params = {
            "module": "account",
            "action": "tokentx",
            "address": address,
            "startblock": start_block,
        }
        if contract_address:
            params["contractaddress"] = contract_address
        return self._paginate_by_page(
            params, max_records=max_records, end_block=end_block
        )

    def get_normal_transactions(self, address: str, start_block: int = 0,
                                max_records: int = 0) -> list[dict]:
        print(f"  [*] Fetching normal transactions from block {start_block:,}...")
        return self._paginate({
            "module": "account", "action": "txlist",
            "address": address, "startblock": start_block,
        }, max_records=max_records)

    def get_internal_transactions(self, address: str, start_block: int = 0,
                                  max_records: int = 0) -> list[dict]:
        print(f"  [*] Fetching internal transactions...")
        return self._paginate({
            "module": "account", "action": "txlistinternal",
            "address": address, "startblock": start_block,
        }, max_records=max_records)

    def get_erc20_transfers(self, address: str, start_block: int = 0,
                             contract_address: str = None,
                             max_records: int = 0) -> list[dict]:
        print(f"  [*] Fetching ERC-20 transfers...")
        params = {"module": "account", "action": "tokentx",
                  "address": address, "startblock": start_block}
        if contract_address:
            params["contractaddress"] = contract_address
        return self._paginate(params, max_records=max_records)

    def get_eth_balance(self, address: str) -> float:
        data = self._get({"module": "account", "action": "balance",
                          "address": address, "tag": "latest"})
        return int(data.get("result", 0)) / 1e18

    def get_contract_abi(self, address: str) -> list | None:
        data = self._get({"module": "contract", "action": "getabi",
                          "address": address})
        if data.get("status") == "1":
            try:
                return json.loads(data["result"])
            except Exception:
                return None
        return None


# ─────────────────────────────────────────────────────────────────
# DATA NORMALIZER
# ─────────────────────────────────────────────────────────────────

_WEI_PER_ETH = 10**18


def _wei_to_eth(value_wei: int) -> Decimal:
    return Decimal(int(value_wei)) / Decimal(_WEI_PER_ETH)


def _sum_wei_as_eth(frame: pd.DataFrame, wei_column: str, eth_column: str) -> float:
    if frame.empty:
        return 0.0
    if wei_column in frame.columns:
        total_wei = sum(int(value) for value in frame[wei_column])
        return float(_wei_to_eth(total_wei))
    if eth_column in frame.columns:
        return float(frame[eth_column].sum())
    return 0.0


def _wei_from_row(row: pd.Series, wei_column: str, eth_column: str) -> int:
    if wei_column in row and pd.notna(row[wei_column]):
        return int(row[wei_column])
    if eth_column in row and pd.notna(row[eth_column]):
        return int(Decimal(str(row[eth_column])) * Decimal(_WEI_PER_ETH))
    return 0


def _wei_series(frame: pd.DataFrame, wei_column: str, eth_column: str) -> pd.Series:
    if wei_column in frame.columns:
        values = [int(value) for value in frame[wei_column]]
    elif eth_column in frame.columns:
        values = [
            int(Decimal(str(value)) * Decimal(_WEI_PER_ETH))
            for value in frame[eth_column]
        ]
    else:
        values = [0] * len(frame)
    return pd.Series(values, index=frame.index, dtype=object)


def _successful_transfer_rows(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    if "is_success" in frame.columns:
        return frame[frame["is_success"].fillna(False).astype(bool)]
    if "isError" in frame.columns:
        return frame[frame["isError"] == 0]
    return frame.iloc[0:0]


def _non_self_transfer_rows(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    if "is_self_transfer" in frame.columns:
        return frame[~frame["is_self_transfer"].fillna(False).astype(bool)]
    if {"from", "to"}.issubset(frame.columns):
        return frame[frame["from"].str.lower() != frame["to"].str.lower()]
    return frame


def _direction_rows(frame: pd.DataFrame, direction: str) -> pd.DataFrame:
    if frame.empty or "direction" not in frame.columns:
        return frame.iloc[0:0]
    return frame[frame["direction"] == direction]


def _deduplicated_internal_transfers(
    normal: pd.DataFrame,
    internal: pd.DataFrame,
) -> pd.DataFrame:
    if internal.empty or normal.empty:
        return internal

    normal_success = _successful_transfer_rows(normal)
    normal_signatures = set()
    for _, row in normal_success.iterrows():
        tx_hash = str(row.get("hash", "")).lower()
        recipient = str(row.get("movement_to", row.get("to", ""))).lower()
        if tx_hash and recipient:
            normal_signatures.add((
                tx_hash,
                str(row.get("from", "")).lower(),
                recipient,
                _wei_from_row(row, "value_wei", "value_eth"),
            ))

    duplicate_mask = []
    for _, row in internal.iterrows():
        tx_hash = str(row.get("hash", "")).lower()
        recipient = str(row.get("movement_to", row.get("to", ""))).lower()
        signature = (
            tx_hash,
            str(row.get("from", "")).lower(),
            recipient,
            _wei_from_row(row, "value_wei", "value_eth"),
        )
        duplicate_mask.append(
            bool(tx_hash and recipient and signature in normal_signatures)
        )
    return internal.loc[~pd.Series(duplicate_mask, index=internal.index)]


def _eth_to_wei(value: object) -> int | None:
    if value is None or pd.isna(value):
        return None
    return int(Decimal(str(value)) * Decimal(_WEI_PER_ETH))


def _format_eth_amount(
    value: object,
    wei_value: object = None,
    min_decimals: int = 5,
) -> str:
    if value is None or pd.isna(value):
        return "Unavailable"
    amount = (
        _wei_to_eth(int(wei_value))
        if wei_value is not None
        else Decimal(str(value))
    )
    whole, _, fraction = format(amount, "f").partition(".")
    fraction = fraction.rstrip("0")
    fraction = fraction.ljust(min_decimals, "0")
    return f"{whole}.{fraction}" if fraction else whole


def _provider_state_with_record_validation(
    state: ProviderState,
    frame: pd.DataFrame,
    component: str,
) -> ProviderState:
    warnings = list(state.warnings)
    if not frame.empty and "execution_status" in frame.columns:
        uncertain_count = int(
            frame["execution_status"].isin({"unknown", "conflict"}).sum()
        )
        if uncertain_count:
            warnings.append(
                f"{uncertain_count} {component} record(s) have unknown or "
                "conflicting execution status."
            )
    if (
        component == "internal"
        and not frame.empty
        and "traceId" in frame.columns
    ):
        missing_trace_count = int(
            (frame["traceId"].isna() | frame["traceId"].eq("")).sum()
        )
        if missing_trace_count:
            warnings.append(
                f"{missing_trace_count} internal record(s) lack a traceId."
            )
    completeness = (
        "partial" if warnings and state.completeness == "complete"
        else state.completeness
    )
    return replace(state, completeness=completeness, warnings=warnings)


class DataNormalizer:
    """Converts raw API responses into clean analysis-ready DataFrames."""

    @staticmethod
    def _status_flag(value) -> str:
        if pd.isna(value):
            return ""
        text = str(value).strip()
        if text in {"0", "1"}:
            return text
        if isinstance(value, (int, float, np.integer, np.floating)):
            if float(value) in {0.0, 1.0}:
                return str(int(value))
        return ""

    @staticmethod
    def _execution_state(is_error, receipt_status=None) -> tuple[str, bool]:
        error = DataNormalizer._status_flag(is_error)
        receipt = DataNormalizer._status_flag(receipt_status)
        error_success = error == "0"
        receipt_success = receipt == "1"
        if error and receipt and error_success != receipt_success:
            return "conflict", False
        if error or receipt:
            success = error_success if error else receipt_success
            return ("success", True) if success else ("failed", False)
        return "unknown", False

    @staticmethod
    def normal_txs(raw: list[dict], source_address: str) -> pd.DataFrame:
        if not raw:
            return pd.DataFrame()

        df   = pd.DataFrame(raw)
        addr = source_address.lower()

        df["blockNumber"]   = df["blockNumber"].astype(int)
        df["timeStamp"]     = pd.to_datetime(df["timeStamp"].astype(int), unit="s", utc=True)
        df["value_wei"] = pd.Series(
            [int(value) for value in df["value"]],
            index=df.index,
            dtype=object,
        )
        df["value_eth_exact"] = df["value_wei"].map(_wei_to_eth)
        df["value_eth"] = df["value_eth_exact"].map(float)
        df["gasUsed"]       = df["gasUsed"].astype(int)
        df["gasPrice_gwei"] = df["gasPrice"].astype(float) / 1e9
        df["gasPrice_wei"] = pd.Series(
            [int(value) for value in df["gasPrice"]],
            index=df.index,
            dtype=object,
        )
        df["txFee_wei"] = pd.Series(
            [
                int(gas_used) * int(gas_price)
                for gas_used, gas_price in zip(df["gasUsed"], df["gasPrice_wei"])
            ],
            index=df.index,
            dtype=object,
        )
        df["txFee_eth_exact"] = df["txFee_wei"].map(_wei_to_eth)
        df["txFee_eth"] = df["txFee_eth_exact"].map(float)
        error_values = (
            df["isError"] if "isError" in df.columns
            else pd.Series(None, index=df.index)
        )
        receipt_values = (
            df["txreceipt_status"] if "txreceipt_status" in df.columns
            else pd.Series(None, index=df.index)
        )
        df["isError"] = pd.Series(
            [
                int(flag) if (flag := DataNormalizer._status_flag(value)) else None
                for value in error_values
            ],
            index=df.index,
            dtype=object,
        )
        df["txreceipt_status"] = receipt_values.map(
            DataNormalizer._status_flag
        )
        execution = [
            DataNormalizer._execution_state(error, receipt)
            for error, receipt in zip(df["isError"], df["txreceipt_status"])
        ]
        df["execution_status"] = [state for state, _ in execution]
        df["is_success"] = [success for _, success in execution]
        df["from"]          = df["from"].str.lower()
        df["to"]            = df["to"].fillna("").str.lower()
        df["call_target"]   = df["to"]
        contract_addresses = (
            df["contractAddress"] if "contractAddress" in df.columns
            else pd.Series("", index=df.index)
        )
        df["contractAddress"] = contract_addresses.fillna("").str.lower()
        df["movement_to"] = np.where(
            df["to"] != "", df["to"], df["contractAddress"]
        )
        df["is_self_transfer"] = (df["from"] == addr) & (df["to"] == addr)

        df["direction"] = np.where(
            df["from"] == addr, "out",
            np.where(df["to"] == addr, "in", "self")
        )

        df["is_contract_call"] = (
            df.get("input", pd.Series("0x", index=df.index)).ne("0x")
        ).astype(int)

        df["function_selector"] = df.get("input", pd.Series("0x", index=df.index)).apply(
            lambda x: x[:10] if isinstance(x, str) and len(x) >= 10 else "0x"
        )

        df["function_name"] = df["function_selector"].map(KNOWN_SELECTORS).fillna("unknown")

        cols = [
            "hash", "blockNumber", "timeStamp", "from", "to", "movement_to",
            "call_target", "contractAddress", "value_wei", "value_eth_exact",
            "value_eth",
            "direction", "is_self_transfer", "gasUsed", "gasPrice_wei",
            "gasPrice_gwei", "txFee_wei", "txFee_eth_exact", "txFee_eth",
            "isError", "txreceipt_status", "execution_status", "is_success",
            "is_contract_call", "function_selector", "function_name",
        ]

        existing = [c for c in cols if c in df.columns]
        return df[existing].drop_duplicates(subset="hash").reset_index(drop=True)

    @staticmethod
    def erc20_transfers(raw: list[dict], source_address: str) -> pd.DataFrame:
        if not raw:
            return pd.DataFrame()

        df   = pd.DataFrame(raw)
        addr = source_address.lower()

        df["timeStamp"]    = pd.to_datetime(df["timeStamp"].astype(int), unit="s", utc=True)
        df["from"]         = df["from"].str.lower()
        df["to"]           = df["to"].str.lower()
        df["contractAddress"] = df["contractAddress"].str.lower()
        raw_values = []
        raw_value_status = []
        for value in df["value"]:
            raw = str(value)
            valid = raw.isdigit()
            raw_values.append(raw)
            raw_value_status.append("valid" if valid else "invalid")
        df["value_raw"] = raw_values
        df["value_raw_status"] = raw_value_status
        decimal_values = []
        decimal_status = []
        for value in df["tokenDecimal"]:
            try:
                if not str(value).isdigit():
                    raise ValueError("tokenDecimal must be an integer")
                decimals = int(value)
                valid = 0 <= decimals <= 255
            except (TypeError, ValueError, OverflowError):
                decimals = None
                valid = False
            decimal_values.append(decimals if valid else None)
            decimal_status.append("valid" if valid else "invalid")
        df["tokenDecimal"] = decimal_values
        df["tokenDecimal_status"] = decimal_status
        df["value_norm"] = [
            (
                float(Decimal(value) / (Decimal(10) ** decimals))
                if decimals is not None and raw_status == "valid" else None
            )
            for value, decimals, raw_status in zip(
                df["value_raw"], decimal_values, raw_value_status
            )
        ]
        df["direction"] = np.where(df["from"] == addr, "out", "in")

        event_ids = []
        occurrence_counts = {}
        for row in df.to_dict("records"):
            tx_hash = str(row.get("hash") or "").lower()
            contract = str(row.get("contractAddress") or "").lower()
            log_index = row.get("logIndex")
            if log_index not in (None, ""):
                event_id = f"{tx_hash}:{str(log_index).lower()}"
            else:
                identity = {
                    "hash": tx_hash,
                    "blockNumber": str(row.get("blockNumber") or ""),
                    "transactionIndex": str(row.get("transactionIndex") or ""),
                    "contractAddress": contract,
                    "from": str(row.get("from") or "").lower(),
                    "to": str(row.get("to") or "").lower(),
                    "value": str(row.get("value_raw") or ""),
                    "tokenDecimal": row.get("tokenDecimal"),
                }
                base_id = json.dumps(identity, sort_keys=True, separators=(",", ":"))
                ordinal = occurrence_counts.get(base_id, 0)
                occurrence_counts[base_id] = ordinal + 1
                event_id = f"{tx_hash}:fallback:{base_id}:{ordinal}"
            event_ids.append(event_id)
        df["event_id"] = event_ids

        cols = [
            "event_id", "hash", "blockNumber", "transactionIndex", "logIndex",
            "timeStamp", "from", "to", "value_raw", "value_raw_status",
            "value_norm",
            "tokenDecimal", "tokenDecimal_status", "tokenSymbol", "tokenName",
            "contractAddress", "direction",
        ]
        existing = [c for c in cols if c in df.columns]
        return df[existing].drop_duplicates(subset="event_id").reset_index(drop=True)

    @staticmethod
    def internal_txs(raw: list[dict], source_address: str) -> pd.DataFrame:
        if not raw:
            return pd.DataFrame()

        df   = pd.DataFrame(raw)
        addr = source_address.lower()

        df["timeStamp"] = pd.to_datetime(df["timeStamp"].astype(int), unit="s", utc=True)
        df["value_wei"] = pd.Series(
            [int(value) for value in df["value"]],
            index=df.index,
            dtype=object,
        )
        df["value_eth_exact"] = df["value_wei"].map(_wei_to_eth)
        df["value_eth"] = df["value_eth_exact"].map(float)
        df["from"]      = df["from"].str.lower()
        df["to"]        = df["to"].fillna("").str.lower()
        contract_addresses = (
            df["contractAddress"] if "contractAddress" in df.columns
            else pd.Series("", index=df.index)
        )
        df["contractAddress"] = contract_addresses.fillna("").str.lower()
        df["movement_to"] = np.where(
            df["to"] != "", df["to"], df["contractAddress"]
        )
        error_values = (
            df["isError"] if "isError" in df.columns
            else pd.Series(None, index=df.index)
        )
        df["isError"] = pd.Series(
            [
                int(flag) if (flag := DataNormalizer._status_flag(value)) else None
                for value in error_values
            ],
            index=df.index,
            dtype=object,
        )
        df["errCode"] = (
            df["errCode"].fillna("").astype(str)
            if "errCode" in df.columns
            else ""
        )
        df["traceId"] = (
            df["traceId"].map(
                lambda value: str(value) if pd.notna(value) else None
            )
            if "traceId" in df.columns
            else None
        )
        execution = [
            DataNormalizer._execution_state(error)
            for error in df["isError"]
        ]
        df["execution_status"] = [state for state, _ in execution]
        df["is_success"] = [success for _, success in execution]
        df["is_self_transfer"] = (df["from"] == addr) & (df["to"] == addr)
        df["direction"] = np.where(df["from"] == addr, "out", "in")

        cols = [
            "hash", "traceId", "blockNumber", "timeStamp", "from", "to",
            "movement_to", "contractAddress", "value_wei", "value_eth_exact",
            "value_eth", "direction", "is_self_transfer", "isError", "errCode",
            "execution_status", "is_success",
        ]
        existing = [c for c in cols if c in df.columns]
        return df[existing].reset_index(drop=True)


# ─────────────────────────────────────────────────────────────────
# LABEL ENRICHER
# ─────────────────────────────────────────────────────────────────

class LabelEnricher:
    """Enriches addresses with known labels and categories."""

    def __init__(self, w3: Web3 = None):
        self.w3     = w3
        self._cache = {}

    def lookup(self, address: str) -> dict:
        addr = address.lower()
        if addr in self._cache:
            return self._cache[addr]

        result = {
            "address":   addr,
            "label":     None,
            "category":  None,
            "ens":       None,
            "is_cex":    False,
            "is_defi":   False,
            "is_mixer":  False,
            "is_bridge": False,
        }

        if addr in KNOWN_LABELS:
            entry               = KNOWN_LABELS[addr]
            result["label"]     = entry["label"]
            result["category"]  = entry["category"]
            result["is_cex"]    = entry["category"] == "cex"
            result["is_defi"]   = entry["category"] == "defi"
            result["is_mixer"]  = entry["category"] == "mixer"
            result["is_bridge"] = entry["category"] == "bridge"

        if self.w3 and not result["label"]:
            try:
                ens_name = self.w3.ens.name(Web3.to_checksum_address(address))
                if ens_name:
                    result["ens"]   = ens_name
                    result["label"] = ens_name
            except Exception:
                pass

        self._cache[addr] = result
        return result

    def enrich_df(self, df: pd.DataFrame, address_col: str) -> pd.DataFrame:
        unique_addrs = df[address_col].dropna().unique()
        if len(unique_addrs) == 0:  # NEW: guard — pd.DataFrame([]) has no columns, avoid KeyError
            out = df.copy()
            for col in (f"{address_col}_label", f"{address_col}_category",
                        f"{address_col}_is_cex", f"{address_col}_is_mixer"):
                out[col] = None
            return out
        records      = [self.lookup(a) for a in unique_addrs]
        label_df     = pd.DataFrame(records).rename(columns={
            "address":  address_col,
            "label":    f"{address_col}_label",
            "category": f"{address_col}_category",
            "ens":      f"{address_col}_ens",
            "is_cex":   f"{address_col}_is_cex",
            "is_mixer": f"{address_col}_is_mixer",
        })
        return df.merge(label_df[[address_col,
                                   f"{address_col}_label",
                                   f"{address_col}_category",
                                   f"{address_col}_is_cex",
                                   f"{address_col}_is_mixer"]],
                        on=address_col, how="left")


class ChainAwareLabelEnricher(LabelEnricher):  # NEW: ChainAwareLayer1Labels
    """Resolve static labels only from the selected chain's label namespace."""  # NEW: ChainAwareLayer1Labels

    def __init__(self, w3: Web3 = None, chain: str = "ethereum"):  # NEW: ChainAwareLayer1Labels
        super().__init__(w3=w3)  # NEW: ChainAwareLayer1Labels
        self.chain = (chain or "ethereum").strip().lower()  # NEW: ChainAwareLayer1Labels

    def lookup(self, address: str) -> dict:  # NEW: ChainAwareLayer1Labels
        addr = address.lower()  # NEW: ChainAwareLayer1Labels
        if addr in self._cache:  # NEW: ChainAwareLayer1Labels
            return self._cache[addr]  # NEW: ChainAwareLayer1Labels

        result = {  # NEW: ChainAwareLayer1Labels
            "address": addr, "label": None, "category": None, "ens": None,  # NEW: ChainAwareLayer1Labels
            "is_cex": False, "is_defi": False, "is_mixer": False, "is_bridge": False,  # NEW: ChainAwareLayer1Labels
        }  # NEW: ChainAwareLayer1Labels
        entry = get_known_label(addr, chain=self.chain)  # NEW: ChainAwareLayer1Labels
        if entry:  # NEW: ChainAwareLayer1Labels
            result["label"] = entry["label"]  # NEW: ChainAwareLayer1Labels
            result["category"] = entry["category"]  # NEW: ChainAwareLayer1Labels
            result["is_cex"] = entry["category"] == "cex"  # NEW: ChainAwareLayer1Labels
            result["is_defi"] = entry["category"] == "defi"  # NEW: ChainAwareLayer1Labels
            result["is_mixer"] = entry["category"] == "mixer"  # NEW: ChainAwareLayer1Labels
            result["is_bridge"] = entry["category"] == "bridge"  # NEW: ChainAwareLayer1Labels

        if self.chain == "ethereum" and self.w3 and not result["label"]:  # NEW: ChainAwareLayer1Labels
            try:  # NEW: ChainAwareLayer1Labels
                ens_name = self.w3.ens.name(Web3.to_checksum_address(address))  # NEW: ChainAwareLayer1Labels
                if ens_name:  # NEW: ChainAwareLayer1Labels
                    result["ens"] = ens_name  # NEW: ChainAwareLayer1Labels
                    result["label"] = ens_name  # NEW: ChainAwareLayer1Labels
            except Exception as exc:  # NEW: ChainAwareLayer1Labels
                print(f"[LabelEnricher] ENS lookup unavailable for {addr}: {exc}")  # NEW: ChainAwareLayer1Labels

        self._cache[addr] = result  # NEW: ChainAwareLayer1Labels
        return result  # NEW: ChainAwareLayer1Labels


# ─────────────────────────────────────────────────────────────────
# PATTERN DETECTOR
# ─────────────────────────────────────────────────────────────────

class PatternDetector:

    @staticmethod
    def detect_bursts(df: pd.DataFrame, window_minutes: int = 60,
                      threshold: int = 5) -> pd.DataFrame:
        """
        Detect transaction bursts using a rolling time window.
        O(n log n) — safe on large wallets (replaces previous O(n²) loop).
        """
        if df.empty:
            return pd.DataFrame()

        df = df.sort_values("timeStamp").copy()

        # Build a time-indexed series for rolling count
        ts_idx       = df.set_index("timeStamp").sort_index()
        window_str   = f"{window_minutes}min"
        rolling_count = ts_idx["hash"].rolling(window_str).count()

        # Find timestamps where the trailing window contains >= threshold txs
        peak_ts = rolling_count[rolling_count >= threshold].index
        if len(peak_ts) == 0:
            return pd.DataFrame()

        bursts = []
        td     = pd.Timedelta(minutes=window_minutes)

        for ts in peak_ts:
            window_start = ts - td
            window_df    = ts_idx.loc[window_start:ts]
            bursts.append({
                "window_start": window_start,
                "tx_count":     len(window_df),
                "total_eth":    window_df["value_eth"].sum() if "value_eth" in window_df.columns else 0.0,
                "unique_peers": pd.concat([
                    window_df.get("from", pd.Series(dtype=str)),
                    window_df.get("to",   pd.Series(dtype=str)),
                ]).nunique(),
            })

        return (
            pd.DataFrame(bursts)
            .drop_duplicates(subset="window_start")
            .sort_values("tx_count", ascending=False)
            .reset_index(drop=True)
        )

    @staticmethod
    def compute_intervals(df: pd.DataFrame) -> dict:
        if len(df) < 2:
            return {}

        df       = df.sort_values("timeStamp").copy()
        df["ts"] = df["timeStamp"].astype(np.int64) // 1_000_000_000
        intervals = df["ts"].diff().dropna()

        return {
            "median_seconds":   float(intervals.median()),
            "min_seconds":      float(intervals.min()),
            "max_seconds":      float(intervals.max()),
            "std_seconds":      float(intervals.std()),
            "likely_automated": float(intervals.median()) < 30,
        }

    @staticmethod
    def time_of_day_profile(df: pd.DataFrame) -> dict:
        """
        Analyse transaction timing to infer likely timezone / operating hours.

        Returns
        -------
        hourly_counts    : dict {hour_UTC: tx_count} for all 24 hours
        peak_hour_utc    : UTC hour with most activity
        active_hours     : list of UTC hours with above-average activity
        dormant_hours    : list of UTC hours with zero activity
        likely_tz_offset : rough UTC offset estimate based on peak activity
                           (assumes most people transact 09:00–22:00 local time)
        concentration    : Gini-like score 0–1; 1 = all txs in one hour,
                           0 = perfectly uniform. High score → likely automated
                           or very concentrated operating window.
        """
        if df.empty or "timeStamp" not in df.columns:
            return {}

        df       = df.copy()
        df["hour"] = df["timeStamp"].dt.hour  # UTC hour 0–23

        hourly   = df.groupby("hour").size().reindex(range(24), fill_value=0)
        total    = hourly.sum()

        if total == 0:
            return {}

        peak_hour = int(hourly.idxmax())
        avg       = total / 24
        active    = sorted(hourly[hourly > avg].index.tolist())
        dormant   = sorted(hourly[hourly == 0].index.tolist())

        # Rough timezone estimate:
        # Assume peak hour corresponds to ~14:00 local (midday-ish activity peak)
        # Clamp to [-12, +14] range
        likely_tz = int(14 - peak_hour)
        likely_tz = max(-12, min(14, likely_tz))

        # Concentration score: normalised Herfindahl index
        shares      = (hourly / total)
        hhi         = float((shares ** 2).sum())          # 1/24 = uniform, 1.0 = all one hour
        hhi_min     = 1 / 24
        concentration = (hhi - hhi_min) / (1 - hhi_min)  # rescale to 0–1

        return {
            "hourly_counts":    hourly.to_dict(),
            "peak_hour_utc":    peak_hour,
            "active_hours":     active,
            "dormant_hours":    dormant,
            "likely_tz_offset": likely_tz,
            "concentration":    round(concentration, 3),
        }


# ─────────────────────────────────────────────────────────────────
# GRAPH BUILDER
# ─────────────────────────────────────────────────────────────────

class GraphBuilder:

    @staticmethod
    def build(df: pd.DataFrame, min_value: float = 0.0,
              enricher: LabelEnricher = None) -> nx.DiGraph:
        G = nx.DiGraph()

        if df.empty:
            return G

        value_col = "value_eth" if "value_eth" in df.columns else "value_norm"

        if "execution_status" in df.columns or "is_success" in df.columns:
            graph_rows = _successful_transfer_rows(df)
        else:
            graph_rows = df[
                df.get("isError", pd.Series(0, index=df.index)) != 1
            ]

        edges = (
            graph_rows.groupby(["from", "to"])
            .agg(weight=(value_col, "sum"), tx_count=("hash", "count"))
            .reset_index()
        )
        edges = edges[edges["weight"] >= min_value]

        for _, row in edges.iterrows():
            if not row["from"] or not row["to"]:
                continue
            G.add_edge(row["from"], row["to"],
                       weight=row["weight"], tx_count=row["tx_count"])

        if enricher:
            for node in G.nodes():
                info = enricher.lookup(node)
                G.nodes[node]["label"]    = info.get("label") or info.get("ens") or ""
                G.nodes[node]["is_cex"]   = info.get("is_cex", False)
                G.nodes[node]["is_mixer"] = info.get("is_mixer", False)

        return G

    @staticmethod
    def get_metrics(G: nx.DiGraph) -> pd.DataFrame:
        if G.number_of_nodes() == 0:
            return pd.DataFrame()

        metrics               = pd.DataFrame(index=list(G.nodes()))
        metrics["in_degree"]  = dict(G.in_degree())
        metrics["out_degree"] = dict(G.out_degree())
        metrics["in_weight"]  = dict(G.in_degree(weight="weight"))
        metrics["out_weight"] = dict(G.out_degree(weight="weight"))
        metrics["net_flow"]   = metrics["in_weight"] - metrics["out_weight"]
        metrics["label"]      = pd.Series(nx.get_node_attributes(G, "label"))
        metrics["is_cex"]     = pd.Series(nx.get_node_attributes(G, "is_cex"))
        metrics["is_mixer"]   = pd.Series(nx.get_node_attributes(G, "is_mixer"))

        if G.number_of_nodes() < 500:
            metrics["betweenness"] = nx.betweenness_centrality(G, weight="weight")

        return metrics.sort_values(
            "betweenness" if "betweenness" in metrics.columns else "in_weight",
            ascending=False
        )

    @staticmethod  # NEW: GraphExport
    def export_graph(  # NEW: GraphExport
        G: nx.DiGraph,  # NEW: GraphExport
        output_dir: str,  # NEW: GraphExport
        filename_stem: str,  # NEW: GraphExport
        formats: list = None,  # NEW: GraphExport  default: ["gexf", "graphml"]
        hops_df: "pd.DataFrame" = None,  # NEW: GraphExport  merges eth_in/out/classification
    ) -> list:  # NEW: GraphExport  returns list of written file paths
        """  # NEW: GraphExport
        Export a NetworkX DiGraph to GEXF and/or GraphML with full node  # NEW: GraphExport
        attribution for Gephi, Maltego, or i2 Analyst's Notebook.  # NEW: GraphExport
        """  # NEW: GraphExport
        if formats is None:  # NEW: GraphExport
            formats = ["gexf", "graphml"]  # NEW: GraphExport

        if G.number_of_nodes() == 0:  # NEW: GraphExport
            return []  # NEW: GraphExport

        try:  # NEW: GraphExport
            os.makedirs(output_dir, exist_ok=True)  # NEW: GraphExport

            # Embed hop-level attributes onto graph nodes if hops_df provided  # NEW: GraphExport
            if hops_df is not None and not hops_df.empty:  # NEW: GraphExport
                hop_map = hops_df.set_index("address").to_dict(orient="index")  # NEW: GraphExport
                for node in G.nodes():  # NEW: GraphExport
                    hop = hop_map.get(node.lower(), {})  # NEW: GraphExport
                    G.nodes[node]["eth_in"]         = float(hop.get("eth_in", 0.0))  # NEW: GraphExport
                    G.nodes[node]["eth_out"]        = float(hop.get("eth_out", 0.0))  # NEW: GraphExport
                    G.nodes[node]["classification"] = str(hop.get("classification", ""))  # NEW: GraphExport
                    G.nodes[node]["cluster_id"]     = int(hop.get("cluster_id", -1))  # NEW: GraphExport

            # Ensure all nodes have base attributes (defaults for missing fields)  # NEW: GraphExport
            for node in G.nodes():  # NEW: GraphExport
                nd = G.nodes[node]  # NEW: GraphExport
                nd.setdefault("label",          "")  # NEW: GraphExport
                nd.setdefault("classification", "")  # NEW: GraphExport
                nd.setdefault("eth_in",         0.0)  # NEW: GraphExport
                nd.setdefault("eth_out",        0.0)  # NEW: GraphExport
                nd.setdefault("is_cex",         False)  # NEW: GraphExport
                nd.setdefault("is_mixer",       False)  # NEW: GraphExport
                nd.setdefault("is_sanctioned",  False)  # NEW: GraphExport
                nd.setdefault("cluster_id",     -1)  # NEW: GraphExport

            written = []  # NEW: GraphExport
            for fmt in formats:  # NEW: GraphExport
                path = os.path.join(output_dir, f"{filename_stem}.{fmt}")  # NEW: GraphExport
                if fmt == "gexf":  # NEW: GraphExport
                    nx.write_gexf(G, path)  # NEW: GraphExport
                elif fmt == "graphml":  # NEW: GraphExport
                    nx.write_graphml(G, path)  # NEW: GraphExport
                else:  # NEW: GraphExport
                    print(f"  [!!] Unknown graph format '{fmt}' — skipping")  # NEW: GraphExport
                    continue  # NEW: GraphExport
                written.append(path)  # NEW: GraphExport
                print(f"  [+] Graph exported ({fmt.upper()}): {path}")  # NEW: GraphExport

            return written  # NEW: GraphExport

        except Exception as e:  # NEW: GraphExport
            print(f"  [!!] Graph export failed: {e} — skipping")  # NEW: GraphExport
            return []  # NEW: GraphExport


# ─────────────────────────────────────────────────────────────────
# SANCTIONS CHECKER — Feature 2                                   # NEW: Feature2
# Downloads the OFAC SDN list, extracts Ethereum addresses,       # NEW: Feature2
# caches locally, and cross-references investigation targets.     # NEW: Feature2
# ─────────────────────────────────────────────────────────────────

class SanctionsChecker:  # NEW: Feature2
    """  # NEW: Feature2
    OFAC SDN screening for Ethereum addresses.  # NEW: Feature2
    Downloads the public SDN CSV, extracts eth: entries,  # NEW: Feature2
    caches to _cache/sanctions_eth.json with configurable TTL.  # NEW: Feature2
    """  # NEW: Feature2

    SDN_URL    = "https://www.treasury.gov/ofac/downloads/sdn.csv"  # NEW: Feature2
    CACHE_FILE = "sanctions_eth.json"  # NEW: Feature2

    def __init__(self, cache_dir: str = None, ttl_hours: int = 6):  # NEW: Feature2
        self._cache_dir  = cache_dir or os.path.join(_SCRIPT_DIR, "_cache")  # NEW: Feature2
        self._ttl        = ttl_hours * 3600  # NEW: Feature2
        self._cache_path = os.path.join(self._cache_dir, self.CACHE_FILE)  # NEW: Feature2
        self._data: dict = {}   # {address_lower: {entity, program}}  # NEW: Feature2
        os.makedirs(self._cache_dir, exist_ok=True)  # NEW: Feature2
        self._refresh_if_stale()  # NEW: Feature2

    def _refresh_if_stale(self):  # NEW: Feature2
        """Download and cache the SDN list if missing or older than TTL."""  # NEW: Feature2
        try:  # NEW: Feature2
            if os.path.exists(self._cache_path):  # NEW: Feature2
                cached = json.loads(open(self._cache_path).read())  # NEW: Feature2
                age    = time.time() - cached.get("fetched_at", 0)  # NEW: Feature2
                if age < self._ttl:  # NEW: Feature2
                    self._data = cached.get("addresses", {})  # NEW: Feature2
                    print(f"  [SanctionsChecker] Cache fresh ({int(age/3600)}h old, "  # NEW: Feature2
                          f"{len(self._data):,} ETH addresses).")  # NEW: Feature2
                    return  # NEW: Feature2

            print("  [SanctionsChecker] Downloading OFAC SDN list...")  # NEW: Feature2
            r = requests.get(self.SDN_URL, timeout=30)  # NEW: Feature2
            r.raise_for_status()  # NEW: Feature2

            addrs: dict = {}  # NEW: Feature2
            entity_name = ""  # NEW: Feature2
            program     = ""  # NEW: Feature2

            # SDN CSV format: each row is one record field; entity name is in col 1.  # NEW: Feature2
            # Ethereum addresses appear as "ETH 0x..." in the "Additional Sanctions Info"  # NEW: Feature2
            # or "ID" fields. We parse all lines for "ETH 0x" tokens.  # NEW: Feature2
            import csv, io  # NEW: Feature2
            reader = csv.reader(io.StringIO(r.text))  # NEW: Feature2
            for row in reader:  # NEW: Feature2
                if not row:  # NEW: Feature2
                    continue  # NEW: Feature2
                row_text = " ".join(str(c) for c in row)  # NEW: Feature2
                # Update entity name from first meaningful name field  # NEW: Feature2
                if len(row) > 1 and row[1].strip() and not row[1].strip().startswith("-"):  # NEW: Feature2
                    entity_name = row[1].strip()  # NEW: Feature2
                if len(row) > 2 and row[2].strip():  # NEW: Feature2
                    program = row[2].strip()  # NEW: Feature2
                # Find all 0x addresses in the row  # NEW: Feature2
                import re  # NEW: Feature2
                for match in re.finditer(r"(?i)(ETH\s+)?(0x[0-9a-fA-F]{40})", row_text):  # NEW: Feature2
                    addr = match.group(2).lower()  # NEW: Feature2
                    addrs[addr] = {"entity": entity_name, "program": program}  # NEW: Feature2

            self._data = addrs  # NEW: Feature2
            cache_obj  = {"addresses": addrs, "fetched_at": time.time()}  # NEW: Feature2
            with open(self._cache_path, "w") as f:  # NEW: Feature2
                json.dump(cache_obj, f)  # NEW: Feature2
            print(f"  [SanctionsChecker] Downloaded {len(addrs):,} ETH addresses. "  # NEW: Feature2
                  f"Cached → {self._cache_path}")  # NEW: Feature2

        except Exception as e:  # NEW: Feature2
            print(f"  [!!] SanctionsChecker: SDN download failed — {e}")  # NEW: Feature2
            print(f"       Continuing without sanctions screening.")  # NEW: Feature2
            # Try loading stale cache as fallback  # NEW: Feature2
            try:  # NEW: Feature2
                if os.path.exists(self._cache_path):  # NEW: Feature2
                    cached     = json.loads(open(self._cache_path).read())  # NEW: Feature2
                    self._data = cached.get("addresses", {})  # NEW: Feature2
                    print(f"  [SanctionsChecker] Using stale cache "  # NEW: Feature2
                          f"({len(self._data):,} addresses).")  # NEW: Feature2
            except Exception:  # NEW: Feature2
                self._data = {}  # NEW: Feature2

    def is_sanctioned(self, address: str) -> dict:  # NEW: Feature2
        """Check if a single address is on the OFAC SDN list."""  # NEW: Feature2
        entry = self._data.get(address.lower())  # NEW: Feature2
        if entry:  # NEW: Feature2
            return {"hit": True, "entity": entry["entity"], "program": entry["program"]}  # NEW: Feature2
        return {"hit": False, "entity": None, "program": None}  # NEW: Feature2

    def check_df(self, df: pd.DataFrame, address_col: str) -> pd.DataFrame:  # NEW: Feature2
        """Add sanctioned_hit (bool) and sanctioned_entity (str) columns to df."""  # NEW: Feature2
        df = df.copy()  # NEW: Feature2
        results = df[address_col].apply(  # NEW: Feature2
            lambda a: self.is_sanctioned(a) if isinstance(a, str) else {"hit": False, "entity": None, "program": None}  # NEW: Feature2
        )  # NEW: Feature2
        df["sanctioned_hit"]    = results.apply(lambda r: r["hit"])  # NEW: Feature2
        df["sanctioned_entity"] = results.apply(lambda r: r["entity"])  # NEW: Feature2
        return df  # NEW: Feature2

    def degrees_from_sanctioned(self, G: nx.DiGraph, address: str) -> int:  # NEW: Feature2
        """BFS distance from address to nearest sanctioned node in G. -1 if none reachable."""  # NEW: Feature2
        addr = address.lower()  # NEW: Feature2
        if addr not in G:  # NEW: Feature2
            return -1  # NEW: Feature2
        visited = {addr}  # NEW: Feature2
        queue   = deque([(addr, 0)])  # NEW: Feature2
        while queue:  # NEW: Feature2
            node, dist = queue.popleft()  # NEW: Feature2
            if self.is_sanctioned(node)["hit"]:  # NEW: Feature2
                return dist  # NEW: Feature2
            for nbr in list(G.successors(node)) + list(G.predecessors(node)):  # NEW: Feature2
                if nbr not in visited:  # NEW: Feature2
                    visited.add(nbr)  # NEW: Feature2
                    queue.append((nbr, dist + 1))  # NEW: Feature2
        return -1  # NEW: Feature2


# ─────────────────────────────────────────────────────────────────
# PRICE ORACLE — Feature 3                                        # NEW: Feature3
# Fetches historical token prices from DefiLlama (free, keyless). # NEW: Feature3
# Caches to _cache/prices.json at daily granularity.             # NEW: Feature3
# ─────────────────────────────────────────────────────────────────

class PriceOracle:  # NEW: Feature3
    """  # NEW: Feature3
    DefiLlama historical price oracle. Adds usd_value column to  # NEW: Feature3
    normal and ERC-20 tx DataFrames.  # NEW: Feature3
    """  # NEW: Feature3

    LLAMA_URL  = "https://coins.llama.fi/prices/historical/{ts}/{coin_id}"  # NEW: Feature3
    CACHE_FILE = "prices_historical.json"  # NEW: Feature3(USD trace) — dedicated filename; core/price_oracle.py owns _cache/prices.json

    def __init__(self, cache_dir: str = None, ttl_hours: int = 24):  # NEW: Feature3
        self._cache_dir  = cache_dir or os.path.join(_SCRIPT_DIR, "_cache")  # NEW: Feature3
        self._ttl        = ttl_hours * 3600  # NEW: Feature3
        self._cache_path = os.path.join(self._cache_dir, self.CACHE_FILE)  # NEW: Feature3
        self._cache: dict = {}  # {"{coin_id}:{date}": price_float}  # NEW: Feature3
        os.makedirs(self._cache_dir, exist_ok=True)  # NEW: Feature3
        self._load_cache()  # NEW: Feature3

    def _load_cache(self):  # NEW: Feature3
        try:  # NEW: Feature3
            if os.path.exists(self._cache_path):  # NEW: Feature3
                with open(self._cache_path) as f:  # NEW: Feature3
                    self._cache = json.load(f)  # NEW: Feature3
        except Exception:  # NEW: Feature3
            self._cache = {}  # NEW: Feature3

    def _save_cache(self):  # NEW: Feature3
        try:  # NEW: Feature3
            with open(self._cache_path, "w") as f:  # NEW: Feature3
                json.dump(self._cache, f)  # NEW: Feature3
        except Exception:  # NEW: Feature3
            pass  # NEW: Feature3

    def _fetch_price(self, coin_id: str, timestamp: "pd.Timestamp") -> "float | None":  # NEW: Feature3
        date    = str(timestamp.date())  # NEW: Feature3
        key     = f"{coin_id}:{date}"  # NEW: Feature3
        if key in self._cache:  # NEW: Feature3
            return self._cache[key]  # NEW: Feature3

        try:  # NEW: Feature3
            ts  = int(timestamp.timestamp())  # NEW: Feature3
            url = self.LLAMA_URL.format(ts=ts, coin_id=coin_id)  # NEW: Feature3
            r   = requests.get(url, timeout=10)  # NEW: Feature3
            r.raise_for_status()  # NEW: Feature3
            d   = r.json()  # NEW: Feature3
            price = d.get("coins", {}).get(coin_id, {}).get("price")  # NEW: Feature3
            if price is not None:  # NEW: Feature3
                self._cache[key] = float(price)  # NEW: Feature3
                self._save_cache()  # NEW: Feature3
            return float(price) if price is not None else None  # NEW: Feature3
        except Exception:  # NEW: Feature3
            return None  # NEW: Feature3

    def get_eth_price(self, timestamp: "pd.Timestamp") -> "float | None":  # NEW: Feature3
        return self._fetch_price("coingecko:ethereum", timestamp)  # NEW: Feature3

    def get_token_price(self, contract_address: str,  # NEW: Feature3
                        timestamp: "pd.Timestamp") -> "float | None":  # NEW: Feature3
        coin_id = f"ethereum:{contract_address.lower()}"  # NEW: Feature3
        return self._fetch_price(coin_id, timestamp)  # NEW: Feature3

    def enrich_normal_txs(self, df: pd.DataFrame) -> pd.DataFrame:  # NEW: Feature3
        """Add usd_value column to a normalised normal_txs DataFrame."""  # NEW: Feature3
        if df.empty:  # NEW: Feature3
            return df  # NEW: Feature3
        df = df.copy()  # NEW: Feature3
        # Sample up to 5 distinct dates to avoid excessive API calls  # NEW: Feature3
        df["usd_value"] = None  # NEW: Feature3
        for idx, row in df.iterrows():  # NEW: Feature3
            try:  # NEW: Feature3
                price = self.get_eth_price(row["timeStamp"])  # NEW: Feature3
                df.at[idx, "usd_value"] = (row["value_eth"] * price) if price else None  # NEW: Feature3
            except Exception:  # NEW: Feature3
                pass  # NEW: Feature3
        return df  # NEW: Feature3

    def enrich_erc20_txs(self, df: pd.DataFrame) -> pd.DataFrame:  # NEW: Feature3
        """Add usd_value column to a normalised erc20_transfers DataFrame."""  # NEW: Feature3
        if df.empty:  # NEW: Feature3
            return df  # NEW: Feature3
        df = df.copy()  # NEW: Feature3
        df["usd_value"] = None  # NEW: Feature3
        for idx, row in df.iterrows():  # NEW: Feature3
            try:  # NEW: Feature3
                price = self.get_token_price(row.get("contractAddress", ""), row["timeStamp"])  # NEW: Feature3
                df.at[idx, "usd_value"] = (row["value_norm"] * price) if price else None  # NEW: Feature3
            except Exception:  # NEW: Feature3
                pass  # NEW: Feature3
        return df  # NEW: Feature3


# ─────────────────────────────────────────────────────────────────
# CLUSTER ANALYZER — Feature 4                                    # NEW: Feature4
# Common-input-ownership heuristic using internal tx co-spending  # NEW: Feature4
# to group wallets likely controlled by the same entity.         # NEW: Feature4
# ─────────────────────────────────────────────────────────────────

class ClusterAnalyzer:  # NEW: Feature4
    """  # NEW: Feature4
    Groups BFS-discovered wallets by common-input-ownership  # NEW: Feature4
    heuristic: two wallets appearing as `from` in internal txs  # NEW: Feature4
    sharing the same parent tx hash are likely co-controlled.  # NEW: Feature4
    Uses nx.connected_components() for cluster assignment.  # NEW: Feature4
    """  # NEW: Feature4

    def __init__(self, enricher: LabelEnricher):  # NEW: Feature4
        self.enricher = enricher  # NEW: Feature4

    def build_clusters(self, internal_df: pd.DataFrame) -> dict:  # NEW: Feature4
        """  # NEW: Feature4
        Returns {address_lower: cluster_id (int)}.  # NEW: Feature4
        cluster_id == -1 means singleton / unclustered.  # NEW: Feature4
        """  # NEW: Feature4
        if internal_df.empty or "hash" not in internal_df.columns:  # NEW: Feature4
            return {}  # NEW: Feature4

        UG = nx.Graph()  # undirected for connected components  # NEW: Feature4

        # Group by tx hash; co-senders in the same tx are linked  # NEW: Feature4
        for tx_hash, grp in internal_df.groupby("hash"):  # NEW: Feature4
            senders = grp["from"].str.lower().unique().tolist()  # NEW: Feature4
            for i in range(len(senders)):  # NEW: Feature4
                UG.add_node(senders[i])  # NEW: Feature4
                for j in range(i + 1, len(senders)):  # NEW: Feature4
                    UG.add_edge(senders[i], senders[j])  # NEW: Feature4

        clusters: dict = {}  # NEW: Feature4
        for cluster_id, component in enumerate(nx.connected_components(UG)):  # NEW: Feature4
            if len(component) < 2:  # NEW: Feature4
                continue  # skip singletons  # NEW: Feature4
            for addr in component:  # NEW: Feature4
                clusters[addr] = cluster_id  # NEW: Feature4

        return clusters  # NEW: Feature4

    def taint_clusters(self, clusters: dict, known_bad: set) -> set:  # NEW: Feature4
        """Return cluster IDs that contain at least one known bad address."""  # NEW: Feature4
        tainted = set()  # NEW: Feature4
        bad_lower = {a.lower() for a in known_bad}  # NEW: Feature4
        for addr, cid in clusters.items():  # NEW: Feature4
            if addr.lower() in bad_lower:  # NEW: Feature4
                tainted.add(cid)  # NEW: Feature4
        return tainted  # NEW: Feature4

    def cluster_report(self, clusters: dict,  # NEW: Feature4
                       hops_df: pd.DataFrame) -> pd.DataFrame:  # NEW: Feature4
        """DataFrame: cluster_id, addresses, contains_known_bad, size."""  # NEW: Feature4
        if not clusters:  # NEW: Feature4
            return pd.DataFrame()  # NEW: Feature4

        # Build known-bad set from KNOWN_LABELS high-risk / mixer entries  # NEW: Feature4
        known_bad = {  # NEW: Feature4
            a.lower() for a, info in get_known_labels_for_chain(  # NEW: ChainAwareLayer1Labels
                getattr(self.enricher, "chain", "ethereum")  # NEW: ChainAwareLayer1Labels
            ).items()  # NEW: ChainAwareLayer1Labels
            if info.get("category") in ("mixer", "high_risk")  # NEW: Feature4
        }  # NEW: Feature4

        from collections import defaultdict  # NEW: Feature4
        cluster_map: dict = defaultdict(list)  # NEW: Feature4
        for addr, cid in clusters.items():  # NEW: Feature4
            cluster_map[cid].append(addr)  # NEW: Feature4

        rows = []  # NEW: Feature4
        for cid, addrs in cluster_map.items():  # NEW: Feature4
            rows.append({  # NEW: Feature4
                "cluster_id":        cid,  # NEW: Feature4
                "addresses":         addrs,  # NEW: Feature4
                "size":              len(addrs),  # NEW: Feature4
                "contains_known_bad": any(a in known_bad for a in addrs),  # NEW: Feature4
            })  # NEW: Feature4

        return pd.DataFrame(rows).sort_values("size", ascending=False).reset_index(drop=True)  # NEW: Feature4


# ─────────────────────────────────────────────────────────────────
# REPORT EXPORTER — Feature 7                                     # NEW: Feature7
# Generates a formatted PDF intelligence report using reportlab.  # NEW: Feature7
# Gracefully degrades if reportlab is not installed.             # NEW: Feature7
# ─────────────────────────────────────────────────────────────────

class ReportExporter:  # NEW: Feature7
    """  # NEW: Feature7
    PDF report generator for investigation and trace results.  # NEW: Feature7
    Requires reportlab (pip install reportlab).  # NEW: Feature7
    """  # NEW: Feature7

    def __init__(self, output_dir: str):  # NEW: Feature7
        self._dir = output_dir  # NEW: Feature7
        os.makedirs(output_dir, exist_ok=True)  # NEW: Feature7

    # ── Internal helpers ─────────────────────────────────────────

    @staticmethod  # NEW: Feature7
    def _styles():  # NEW: Feature7
        styles = getSampleStyleSheet()  # NEW: Feature7
        styles.add(ParagraphStyle(name="SmallCode",  # NEW: Feature7
                                  parent=styles["Code"], fontSize=7, leading=9))  # NEW: Feature7
        styles.add(ParagraphStyle(name="TinyNormal",  # NEW: Feature7
                                  parent=styles["Normal"], fontSize=8, leading=10))  # NEW: Feature7
        return styles  # NEW: Feature7

    @staticmethod  # NEW: Feature7
    def _abbreviate_address(addr: str, head: int = 6, tail: int = 4) -> str:  # NEW: Feature7 — FIX2
        """Abbreviate long addresses/hashes to 0xabcdef...wxyz format."""  # NEW: Feature7 — FIX2
        if not isinstance(addr, str) or len(addr) <= head + tail + 3:  # NEW: Feature7 — FIX2
            return addr  # NEW: Feature7 — FIX2
        return f"{addr[:head]}...{addr[-tail:]}"  # NEW: Feature7 — FIX2

    @staticmethod  # NEW: Feature7
    def _severity_color(severity: str):  # NEW: Feature7
        return {  # NEW: Feature7
            "critical": rl_colors.HexColor("#8B0000"),  # NEW: Feature7
            "high":     rl_colors.HexColor("#CC0000"),  # NEW: Feature7
            "medium":   rl_colors.HexColor("#E87722"),  # NEW: Feature7
            "low":      rl_colors.HexColor("#228B22"),  # NEW: Feature7
        }.get(severity, rl_colors.black)  # NEW: Feature7

    @staticmethod  # NEW: Feature7
    def _tbl_style(header_bg=None):  # NEW: Feature7
        bg = header_bg or rl_colors.HexColor("#2C3E50")  # NEW: Feature7
        return TableStyle([  # NEW: Feature7
            ("BACKGROUND",  (0, 0), (-1, 0),  bg),  # NEW: Feature7
            ("TEXTCOLOR",   (0, 0), (-1, 0),  rl_colors.white),  # NEW: Feature7
            ("FONTSIZE",    (0, 0), (-1, -1), 8),  # NEW: Feature7
            ("FONTNAME",    (0, 0), (-1, 0),  "Helvetica-Bold"),  # NEW: Feature7
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),  # NEW: Feature7
             [rl_colors.white, rl_colors.HexColor("#F5F5F5")]),  # NEW: Feature7
            ("GRID",        (0, 0), (-1, -1), 0.25, rl_colors.grey),  # NEW: Feature7
            ("VALIGN",      (0, 0), (-1, -1), "MIDDLE"),  # NEW: Feature7
            ("LEFTPADDING", (0, 0), (-1, -1), 4),  # NEW: Feature7
            ("RIGHTPADDING",(0, 0), (-1, -1), 4),  # NEW: Feature7
        ])  # NEW: Feature7

    def _write_export_manifest(self, artifact_path, report_type, chain, address):  # NEW: ExportManifest
        """Write a digest sidecar for an exported PDF; this is not a signed seal."""  # NEW: ExportManifest
        digest = hashlib.sha256()  # NEW: ExportManifest
        with open(artifact_path, "rb") as artifact:  # NEW: ExportManifest
            for chunk in iter(lambda: artifact.read(1024 * 1024), b""):  # NEW: ExportManifest
                digest.update(chunk)  # NEW: ExportManifest
        stat = os.stat(artifact_path)  # NEW: ExportManifest
        manifest = {  # NEW: ExportManifest
            "manifest_version": 1,  # NEW: ExportManifest
            "manifest_type": "local_export_digest",  # NEW: ExportManifest
            "generated_at": datetime.now(timezone.utc).isoformat(),  # NEW: ExportManifest
            "report_type": report_type,  # NEW: ExportManifest
            "subject": {  # NEW: ExportManifest
                "chain": str(chain or "").lower(),  # NEW: ExportManifest
                "address": str(address or "").lower(),  # NEW: ExportManifest
            },  # NEW: ExportManifest
            "artifact": {  # NEW: ExportManifest
                "filename": os.path.basename(artifact_path),  # NEW: ExportManifest
                "size_bytes": stat.st_size,  # NEW: ExportManifest
                "hash_algorithm": "sha256",  # NEW: ExportManifest
                "sha256": digest.hexdigest(),  # NEW: ExportManifest
            },  # NEW: ExportManifest
            "limitations": [  # NEW: ExportManifest
                "Digest detects changes only when this manifest is independently trusted.",  # NEW: ExportManifest
                "Manifest is unsigned and does not establish source completeness or authenticity.",  # NEW: ExportManifest
            ],  # NEW: ExportManifest
        }  # NEW: ExportManifest
        manifest_path = artifact_path + ".manifest.json"  # NEW: ExportManifest
        temporary_path = None  # NEW: ExportManifest
        try:  # NEW: ExportManifest
            with tempfile.NamedTemporaryFile(  # NEW: ExportManifest
                mode="w",  # NEW: ExportManifest
                encoding="utf-8",  # NEW: ExportManifest
                dir=self._dir,  # NEW: ExportManifest
                prefix=".export-manifest-",  # NEW: ExportManifest
                suffix=".tmp",  # NEW: ExportManifest
                delete=False,  # NEW: ExportManifest
            ) as temporary_file:  # NEW: ExportManifest
                temporary_path = temporary_file.name  # NEW: ExportManifest
                json.dump(manifest, temporary_file, indent=2, sort_keys=True)  # NEW: ExportManifest
                temporary_file.write("\n")  # NEW: ExportManifest
                temporary_file.flush()  # NEW: ExportManifest
                os.fsync(temporary_file.fileno())  # NEW: ExportManifest
            os.replace(temporary_path, manifest_path)  # NEW: ExportManifest
        except Exception:  # NEW: ExportManifest
            if temporary_path and os.path.exists(temporary_path):  # NEW: ExportManifest
                os.unlink(temporary_path)  # NEW: ExportManifest
            raise  # NEW: ExportManifest
        return manifest_path  # NEW: ExportManifest

    @staticmethod  # NEW: ExportManifest
    def verify_export_manifest(manifest_path):  # NEW: ExportManifest
        """Check a neighboring artifact against its unsigned digest manifest."""  # NEW: ExportManifest
        with open(manifest_path, "r", encoding="utf-8") as manifest_file:  # NEW: ExportManifest
            manifest = json.load(manifest_file)  # NEW: ExportManifest
        if (  # NEW: ExportManifest
            not isinstance(manifest, dict)  # NEW: ExportManifest
            or manifest.get("manifest_version") != 1  # NEW: ExportManifest
            or manifest.get("manifest_type") != "local_export_digest"  # NEW: ExportManifest
            or not isinstance(manifest.get("artifact"), dict)  # NEW: ExportManifest
        ):  # NEW: ExportManifest
            raise ValueError("Unsupported or malformed export manifest")  # NEW: ExportManifest
        artifact = manifest["artifact"]  # NEW: ExportManifest
        filename = artifact.get("filename")  # NEW: ExportManifest
        expected_digest = artifact.get("sha256")  # NEW: ExportManifest
        expected_size = artifact.get("size_bytes")  # NEW: ExportManifest
        try:  # NEW: ExportManifest
            digest_bytes = bytes.fromhex(expected_digest)  # NEW: ExportManifest
        except (TypeError, ValueError) as exc:  # NEW: ExportManifest
            raise ValueError("Invalid SHA-256 digest in export manifest") from exc  # NEW: ExportManifest
        if (  # NEW: ExportManifest
            not isinstance(filename, str)  # NEW: ExportManifest
            or not filename  # NEW: ExportManifest
            or os.path.basename(filename) != filename  # NEW: ExportManifest
            or artifact.get("hash_algorithm") != "sha256"  # NEW: ExportManifest
            or len(digest_bytes) != 32  # NEW: ExportManifest
            or type(expected_size) is not int  # NEW: ExportManifest
            or expected_size < 0  # NEW: ExportManifest
        ):  # NEW: ExportManifest
            raise ValueError("Invalid artifact entry in export manifest")  # NEW: ExportManifest
        artifact_path = os.path.join(os.path.dirname(manifest_path), filename)  # NEW: ExportManifest
        digest = hashlib.sha256()  # NEW: ExportManifest
        with open(artifact_path, "rb") as artifact_file:  # NEW: ExportManifest
            for chunk in iter(lambda: artifact_file.read(1024 * 1024), b""):  # NEW: ExportManifest
                digest.update(chunk)  # NEW: ExportManifest
        actual_size = os.path.getsize(artifact_path)  # NEW: ExportManifest
        digest_matches = digest.hexdigest() == expected_digest.lower()  # NEW: ExportManifest
        size_matches = actual_size == expected_size  # NEW: ExportManifest
        return {  # NEW: ExportManifest
            "status": "verified" if digest_matches and size_matches else "mismatch",  # NEW: ExportManifest
            "digest_matches": digest_matches,  # NEW: ExportManifest
            "size_matches": size_matches,  # NEW: ExportManifest
            "artifact_path": artifact_path,  # NEW: ExportManifest
        }  # NEW: ExportManifest

    def _timeline_drawing(self, ts: "pd.DataFrame",  # NEW: Feature7
                          width: float = 450, height: float = 80) -> Drawing:  # NEW: Feature7
        """Simple bar chart of monthly tx counts using reportlab shapes."""  # NEW: Feature7
        d   = Drawing(width, height)  # NEW: Feature7
        if ts.empty:  # NEW: Feature7
            return d  # NEW: Feature7
        counts    = ts["tx_count"].tolist()  # NEW: Feature7
        max_count = max(counts) or 1  # NEW: Feature7
        n         = len(counts)  # NEW: Feature7
        bar_w     = max(2, (width - 20) / max(n, 1))  # NEW: Feature7
        for i, cnt in enumerate(counts):  # NEW: Feature7
            bar_h = (cnt / max_count) * (height - 10)  # NEW: Feature7
            x     = 10 + i * bar_w  # NEW: Feature7
            y     = 0  # NEW: Feature7
            rect  = Rect(x, y, bar_w - 1, bar_h,  # NEW: Feature7
                         fillColor=rl_colors.HexColor("#2980B9"),  # NEW: Feature7
                         strokeColor=None)  # NEW: Feature7
            d.add(rect)  # NEW: Feature7
        return d  # NEW: Feature7

    # ── Investigation report ─────────────────────────────────────

    def export_investigation(self, report: dict, chain_cfg: dict) -> str:  # NEW: Feature7
        """Generate PDF for a WalletInvestigator.investigate() result."""  # NEW: Feature7
        addr   = report.get("address", "unknown")  # NEW: Feature7
        short  = f"{addr[:8]}...{addr[-4:]}"  # NEW: Feature7
        fname  = f"investigation_{short}.pdf"  # NEW: Feature7
        path   = os.path.join(self._dir, fname)  # NEW: Feature7
        token  = chain_cfg.get("native_token", "ETH")  # NEW: Feature7
        styles = self._styles()  # NEW: Feature7

        try:  # NEW: Feature7
            doc    = SimpleDocTemplate(path, pagesize=letter,  # NEW: Feature7
                                       leftMargin=0.6*inch, rightMargin=0.6*inch,  # NEW: Feature7
                                       topMargin=0.7*inch, bottomMargin=0.7*inch)  # NEW: Feature7
            story  = []  # NEW: Feature7
            normal = styles["Normal"]  # NEW: Feature7
            h1     = styles["Heading1"]  # NEW: Feature7
            h2     = styles["Heading2"]  # NEW: Feature7
            small  = styles["TinyNormal"]  # NEW: Feature7

            # ── 1. Cover page ─────────────────────────────────────
            story.append(Paragraph("INTELLIGENCE REPORT", h1))  # NEW: Feature7
            story.append(Spacer(1, 0.15*inch))  # NEW: Feature7
            ident = report.get("identity", {})  # NEW: Feature7
            cover_data = [  # NEW: Feature7
                ["Target Address", addr],  # NEW: Feature7
                ["Chain", f"{report.get('chain','').upper()} ({chain_cfg.get('explorer_name','')})"],  # NEW: Feature7
                ["Generated", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")],  # NEW: Feature7
                ["Known Label", ident.get("label") or "Unknown"],  # NEW: Feature7
                ["Category", ident.get("category") or "Unknown"],  # NEW: Feature7
                ["Is Contract", str(ident.get("is_contract", False))],  # NEW: Feature7
                [
                    "Balance",
                    (
                        f"{_format_eth_amount(ident.get('balance_eth'), ident.get('balance_wei'))} {token}"
                        if ident.get("balance_eth") is not None
                        else "Unavailable"
                    ),
                ],  # NEW: Feature7
            ]  # NEW: Feature7
            t = Table(cover_data, colWidths=[1.8*inch, 5*inch])  # NEW: Feature7
            t.setStyle(self._tbl_style())  # NEW: Feature7
            story.append(t)  # NEW: Feature7
            story.append(Spacer(1, 0.2*inch))  # NEW: Feature7

            # ── 2. Executive summary ──────────────────────────────
            story.append(Paragraph("Executive Summary", h2))  # NEW: Feature7
            flags = report.get("risk_flags", [])  # NEW: Feature7
            bs    = report.get("balance_sheet", {})  # NEW: Feature7
            high_flags = [f for f in flags if f["severity"] in ("critical", "high")]  # NEW: Feature7
            if high_flags:  # NEW: Feature7
                summary_txt = (  # NEW: Feature7
                    f"This wallet triggered {len(flags)} risk flag(s), "  # NEW: Feature7
                    f"including {len(high_flags)} high/critical severity finding(s): "  # NEW: Feature7
                    + "; ".join(f['rule'] for f in high_flags[:3])  # NEW: Feature7
                    + (". Further manual review is recommended." if len(high_flags) > 3 else ".")  # NEW: Feature7
                )  # NEW: Feature7
            else:  # NEW: Feature7
                received = bs.get("total_received")
                known_share = bs.get(
                    "known_destination_share_pct", bs.get("accounted_pct")
                )
                received_text = (
                    _format_eth_amount(received, bs.get("total_received_wei"))
                    if received is not None and not pd.isna(received)
                    else "unavailable"
                )
                known_share_text = (
                    f"{known_share:.1f}%"
                    if known_share is not None and not pd.isna(known_share)
                    else "unavailable"
                )
                summary_txt = (  # NEW: Feature7
                    f"No high-severity risk flags were triggered. "  # NEW: Feature7
                    f"The wallet received {received_text} {token}; "  # NEW: Feature7
                    f"known-destination share: {known_share_text}. "  # NEW: Feature7
                    f"Reconciliation status: "  # NEW: BalanceSheetFetchCompleteness
                    f"{bs.get('reconciliation_status', 'partial')}."  # NEW: BalanceSheetFetchCompleteness
                )  # NEW: Feature7
            story.append(Paragraph(summary_txt, normal))  # NEW: Feature7
            story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 3. Balance sheet table ────────────────────────────
            story.append(Paragraph("Balance Sheet", h2))  # NEW: Feature7
            if bs:  # NEW: Feature7
                MIXER_COLOR  = rl_colors.HexColor("#FFCCCC")  # NEW: Feature7
                UNKN_COLOR   = rl_colors.HexColor("#FFF3CD")  # NEW: Feature7
                KNOWN_COLOR  = rl_colors.HexColor("#D4EDDA")  # NEW: Feature7
                bs_data = [["Category", f"Amount ({token})", "Notes"]]  # NEW: Feature7
                bs_rows = [  # NEW: Feature7
                    ("Status", bs.get("status", "partial"), "", None),  # NEW: BalanceSheetFetchCompleteness
                    ("Reconciliation Status", bs.get("reconciliation_status", "partial"), "", None),  # NEW: BalanceSheetFetchCompleteness
                    ("Total Received",    bs.get("total_received", 0.0),   "", None),  # NEW: Feature7
                    ("Opening Balance Status", bs.get("opening_balance_status", "unavailable"), "", None),  # NEW: BalanceSheetReconciliationScope
                    ("Opening Balance",   bs.get("opening_balance_eth"),   "", None),  # NEW: BalanceSheetReconciliationScope
                    ("→ To CEX",          bs.get("to_known_cex", 0.0),     "", KNOWN_COLOR),  # NEW: Feature7
                    ("→ To DeFi",         bs.get("to_known_defi", 0.0),    "", KNOWN_COLOR),  # NEW: Feature7
                    ("→ To Bridge",       bs.get("to_known_bridge", 0.0),  "", KNOWN_COLOR),  # NEW: Feature7
                    ("→ To Mixer",        bs.get("to_known_mixer", 0.0),   "⚠️" if bs.get("to_known_mixer") is not None and bs.get("to_known_mixer") > 0 else "", MIXER_COLOR if bs.get("to_known_mixer") is not None and bs.get("to_known_mixer") > 0 else None),  # NEW: Feature7
                    ("→ To Known High-Risk", bs.get("to_known_high_risk", 0.0), "Source-labelled high-risk destination", MIXER_COLOR if bs.get("to_known_high_risk") else None),
                    ("→ To Unknown",      bs.get("to_unknown", 0.0),       "", UNKN_COLOR),  # NEW: Feature7
                    (
                        "Labeled Recipient Addresses",
                        f"{bs.get('labeled_recipient_addresses', 'Unavailable')} / "
                        f"{bs.get('recipient_addresses_total', 'Unavailable')}",
                        "Unique nonzero ETH destinations in fetched history",
                        None,
                    ),
                    ("Total Outflows",    bs.get("total_outflows"),        "", None),  # NEW: BalanceSheetReconciliationScope
                    ("Fees Paid",         bs.get("fees_paid", 0.0),        "", None),  # NEW: Feature7
                    ("Current Balance",   bs.get("current_balance", 0.0),  "", None),  # NEW: Feature7
                    (
                        "Reconciliation Residual",
                        bs.get("reconciliation_residual", bs.get("unaccounted")),
                        "",
                        None,
                    ),  # NEW: BalanceSheetMetricSemantics
                ]  # NEW: Feature7
                row_colors = []  # NEW: Feature7
                wei_by_label = {
                    "Total Received": "total_received_wei",
                    "Opening Balance": "opening_balance_wei",
                    "→ To CEX": "to_known_cex_wei",
                    "→ To DeFi": "to_known_defi_wei",
                    "→ To Bridge": "to_known_bridge_wei",
                    "→ To Mixer": "to_known_mixer_wei",
                    "→ To Known High-Risk": "to_known_high_risk_wei",
                    "→ To Unknown": "to_unknown_wei",
                    "Total Outflows": "total_outflows_wei",
                    "Fees Paid": "fees_paid_wei",
                    "Current Balance": "current_balance_wei",
                    "Reconciliation Residual": "reconciliation_residual_wei",
                }
                for label, val, note, color in bs_rows:  # NEW: Feature7
                    if (
                        isinstance(val, (int, float, np.number))
                        and not pd.isna(val)
                    ):
                        value_text = _format_eth_amount(
                            val,
                            bs.get(wei_by_label.get(label)),
                        )
                    else:
                        value_text = (
                            str(val) if val is not None else "Unavailable"
                        )
                    bs_data.append([label, value_text, note])  # NEW: Feature7
                    row_colors.append(color)  # NEW: Feature7
                t2 = Table(bs_data, colWidths=[2.2*inch, 2.5*inch, 2.3*inch])  # NEW: Feature7 — FIX3
                t2.setStyle(self._tbl_style())  # NEW: Feature7
                for i, color in enumerate(row_colors, start=1):  # NEW: Feature7
                    if color:  # NEW: Feature7
                        t2.setStyle(TableStyle([("BACKGROUND", (0, i), (-1, i), color)]))  # NEW: Feature7
                story.append(t2)  # NEW: Feature7
                if bs.get("usd_valuation_basis"):
                    story.append(Paragraph(
                        f"USD valuation status: {bs.get('usd_valuation_status', 'unavailable')}. "
                        f"USD valuation: {bs['usd_valuation_basis']} "
                        f"Timestamp: {bs.get('usd_valuation_timestamp') or 'unavailable'}.",
                        styles["TinyNormal"],
                    ))
                if bs.get("residual_scope_note"):
                    story.append(Paragraph(
                        bs["residual_scope_note"], styles["TinyNormal"]
                    ))
                story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 4. Risk flags table ───────────────────────────────
            story.append(Paragraph("Risk Flags", h2))  # NEW: Feature7
            if flags:  # NEW: Feature7
                rf_data = [["Severity", "Rule", "Evidence"]]  # NEW: Feature7
                sev_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}  # NEW: Feature7
                for f in sorted(flags, key=lambda x: sev_order.get(x["severity"], 4)):  # NEW: Feature7
                    rf_data.append([f["severity"].upper(), f["rule"],  # NEW: Feature7
                                    Paragraph(f["evidence"][:200], styles["TinyNormal"])])  # NEW: Feature7
                t3 = Table(rf_data, colWidths=[0.8*inch, 2*inch, 3.6*inch])  # NEW: Feature7
                t3_style = self._tbl_style()  # NEW: Feature7
                for i, f in enumerate(sorted(flags, key=lambda x: sev_order.get(x["severity"], 4)), start=1):  # NEW: Feature7
                    t3_style.add("TEXTCOLOR", (0, i), (0, i), self._severity_color(f["severity"]))  # NEW: Feature7
                    t3_style.add("FONTNAME",  (0, i), (0, i), "Helvetica-Bold")  # NEW: Feature7
                t3.setStyle(t3_style)  # NEW: Feature7
                story.append(t3)  # NEW: Feature7
            else:  # NEW: Feature7
                story.append(Paragraph("No risk flags triggered.", normal))  # NEW: Feature7
            story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 5. Top counterparties ─────────────────────────────
            story.append(Paragraph("Top Counterparties", h2))  # NEW: Feature7
            cps = report.get("counterparties", pd.DataFrame())  # NEW: Feature7
            if not cps.empty:  # NEW: Feature7
                for title, col, count_col in [  # NEW: Feature7
                    ("Top 10 Funders",    "eth_received", "recv_count"),  # NEW: Feature7
                    ("Top 10 Recipients", "eth_sent",     "sent_count"),  # NEW: Feature7
                ]:  # NEW: Feature7
                    story.append(Paragraph(title, styles["Heading3"]))  # NEW: Feature7
                    subset = _rank_counterparties(cps, col, n=10)  # NEW: CounterpartyRankingParity
                    if not subset.empty:  # NEW: Feature7
                        cp_data = [["Address / Label", f"{token}", "Txs"]]  # NEW: Feature7
                        for _, r in subset.iterrows():  # NEW: Feature7
                            lbl = self._abbreviate_address(r.get("address_label") or r["address"], 10, 6)  # NEW: Feature7 — FIX2
                            cp_data.append([
                                lbl,
                                _format_eth_amount(r[col], r.get(f"{col}_wei")),
                                str(int(r[count_col])),
                            ])  # NEW: Feature7 — FIX1
                        t4 = Table(cp_data, colWidths=[3.8*inch, 1.7*inch, 0.8*inch])  # NEW: Feature7 — FIX3
                        t4.setStyle(self._tbl_style())  # NEW: Feature7
                        story.append(t4)  # NEW: Feature7
                        story.append(Spacer(1, 0.1*inch))  # NEW: Feature7

            # ── 6. Activity timeline ──────────────────────────────
            story.append(Paragraph("Activity Timeline", h2))  # NEW: Feature7
            ts = report.get("time_series", pd.DataFrame())  # NEW: Feature7
            if not ts.empty:  # NEW: Feature7
                drawing = self._timeline_drawing(ts)  # NEW: Feature7
                story.append(drawing)  # NEW: Feature7
                story.append(Spacer(1, 0.1*inch))  # NEW: Feature7

            # ── 7. Bridge events ──────────────────────────────────
            bridge_df = report.get("bridge_events", pd.DataFrame())  # NEW: Feature7
            if not bridge_df.empty:  # NEW: Feature7
                story.append(Paragraph("Cross-Chain Bridge Events", h2))  # NEW: Feature7
                br_data = [["Timestamp", "Bridge", f"Amount ({token})", "Destination", "Method"]]  # NEW: Feature7
                for _, row in bridge_df.iterrows():  # NEW: Feature7
                    br_data.append([  # NEW: Feature7
                        str(row.get("timestamp", ""))[:16],  # NEW: Feature7
                        row.get("bridge_name", ""),  # NEW: Feature7
                        f"{row.get('amount_eth', 0.0):.8f}",  # NEW: Feature7 — FIX1
                        row.get("destination_chain", "").upper(),  # NEW: Feature7
                        row.get("match_method", ""),  # NEW: Feature7
                    ])  # NEW: Feature7
                t5 = Table(br_data, colWidths=[1.4*inch, 2*inch, 1.4*inch, 1*inch, 1*inch])  # NEW: Feature7 — FIX3
                t5.setStyle(self._tbl_style())  # NEW: Feature7
                story.append(t5)  # NEW: Feature7
                story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 8. Raw tx appendix ────────────────────────────────
            story.append(PageBreak())  # NEW: Feature7
            story.append(Paragraph("Transaction Appendix (first 200 rows)", h2))  # NEW: Feature7
            raw_normal = report.get("raw_data", {}).get("normal", pd.DataFrame())  # NEW: Feature7
            if not raw_normal.empty:  # NEW: Feature7
                cols    = ["hash", "timeStamp", "from", "to", "value_eth", "direction"]  # NEW: Feature7
                display = raw_normal[[c for c in cols if c in raw_normal.columns]].head(200)  # NEW: Feature7
                # Customize headers with better formatting
                headers = ["Tx Hash", "Timestamp", "From", "To", "Value (ETH)", "Direction"]  # NEW: Feature7 — FIX2
                tx_data = [headers]  # NEW: Feature7 — FIX2
                for _, row in display.iterrows():  # NEW: Feature7
                    row_vals = []  # NEW: Feature7 — FIX2
                    for i, v in enumerate(row):  # NEW: Feature7 — FIX2
                        col_name = cols[i]  # NEW: Feature7 — FIX2
                        if col_name in ("hash", "from", "to"):  # NEW: Feature7 — FIX2
                            v = self._abbreviate_address(str(v), 6, 4)  # NEW: Feature7 — FIX2
                        elif col_name == "value_eth":  # NEW: Feature7 — FIX2
                            v = f"{float(v):.8f}"  # NEW: Feature7 — FIX1 + FIX2
                        row_vals.append(Paragraph(str(v), styles["SmallCode"]))  # NEW: Feature7 — FIX2
                    tx_data.append(row_vals)  # NEW: Feature7 — FIX2
                # Better column widths for abbreviated addresses  # NEW: Feature7 — FIX3
                col_w = [1.0*inch, 1.1*inch, 1.1*inch, 1.1*inch, 1.0*inch, 0.7*inch]  # NEW: Feature7 — FIX3
                t6 = Table(tx_data, colWidths=col_w, repeatRows=1)  # NEW: Feature7
                t6_style = self._tbl_style()  # NEW: Feature7 — FIX3
                t6_style.add("ROWPADDING", (0, 0), (-1, -1), 3)  # NEW: Feature7 — FIX3
                t6.setStyle(t6_style)  # NEW: Feature7 — FIX3
                story.append(t6)  # NEW: Feature7

            doc.build(story)  # NEW: Feature7
            manifest_path = self._write_export_manifest(  # NEW: ExportManifest
                path, "investigation_pdf", report.get("chain"), addr  # NEW: ExportManifest
            )  # NEW: ExportManifest
            print(f"  [+] PDF report exported: {path}")  # NEW: Feature7
            print(f"  [+] Export digest manifest: {manifest_path}")  # NEW: ExportManifest
            return path  # NEW: Feature7

        except Exception as e:  # NEW: Feature7
            print(f"  [!!] PDF export (investigation) failed: {e}")  # NEW: Feature7
            return ""  # NEW: Feature7

    # ── Trace report ─────────────────────────────────────────────

    def export_trace(self, result: dict, chain_cfg: dict) -> str:  # NEW: Feature7
        """Generate PDF for a MultiHopTracer.trace() result."""  # NEW: Feature7
        seed   = result.get("seed", "unknown")  # NEW: Feature7
        short  = f"{seed[:8]}...{seed[-4:]}"  # NEW: Feature7
        fname  = f"trace_{short}_{result.get('direction','')}.pdf"  # NEW: Feature7
        path   = os.path.join(self._dir, fname)  # NEW: Feature7
        token  = chain_cfg.get("native_token", "ETH")  # NEW: Feature7
        styles = self._styles()  # NEW: Feature7

        try:  # NEW: Feature7
            doc    = SimpleDocTemplate(path, pagesize=letter,  # NEW: Feature7
                                       leftMargin=0.6*inch, rightMargin=0.6*inch,  # NEW: Feature7
                                       topMargin=0.7*inch, bottomMargin=0.7*inch)  # NEW: Feature7
            story  = []  # NEW: Feature7
            normal = styles["Normal"]  # NEW: Feature7
            h1     = styles["Heading1"]  # NEW: Feature7
            h2     = styles["Heading2"]  # NEW: Feature7

            # ── 1. Cover page ─────────────────────────────────────
            story.append(Paragraph("MULTI-HOP TRACE REPORT", h1))  # NEW: Feature7
            summary = result.get("summary", {})  # NEW: Feature7
            cover_data = [  # NEW: Feature7
                ["Seed Address", seed],  # NEW: Feature7
                ["Chain", f"{result.get('chain','').upper()} ({chain_cfg.get('explorer_name','')})"],  # NEW: Feature7
                ["Direction", result.get("direction", "")],  # NEW: Feature7
                ["Generated", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")],  # NEW: Feature7
            ]  # NEW: Feature7
            t = Table(cover_data, colWidths=[1.8*inch, 5*inch])  # NEW: Feature7
            t.setStyle(self._tbl_style())  # NEW: Feature7
            story.append(t)  # NEW: Feature7
            story.append(Spacer(1, 0.2*inch))  # NEW: Feature7

            # ── 2. Summary stats ──────────────────────────────────
            story.append(Paragraph("Summary Statistics", h2))  # NEW: Feature7
            stat_data = [  # NEW: Feature7
                ["Addresses traced",    summary.get("total_addresses_traced", 0)],  # NEW: Feature7
                ["Graph edges",         summary.get("total_edges", 0)],  # NEW: Feature7
                ["Max depth",           summary.get("max_depth_reached", 0)],  # NEW: Feature7
                [f"Total {token} traced", f"{summary.get('total_eth_traced', 0.0):.8f}"],  # NEW: Feature7 — FIX1
                ["Exchange endpoints",  summary.get("exchange_endpoints", 0)],  # NEW: Feature7
                ["Mixer endpoints",     summary.get("mixer_endpoints", 0)],  # NEW: Feature7
                ["High-volume halted",  summary.get("high_volume_halted", 0)],  # NEW: Feature7
            ]  # NEW: Feature7
            t2 = Table(stat_data, colWidths=[2.5*inch, 4*inch])  # NEW: Feature7
            t2.setStyle(self._tbl_style())  # NEW: Feature7
            story.append(t2)  # NEW: Feature7
            story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 3. Hop-by-hop table ───────────────────────────────
            story.append(Paragraph("Hop-by-Hop Breakdown", h2))  # NEW: Feature7
            hops_df = result.get("hops", pd.DataFrame())  # NEW: Feature7
            if not hops_df.empty:  # NEW: Feature7
                hop_data = [["Address", "Depth", "Classification",  # NEW: Feature7
                              f"{token} In", f"{token} Out", "Halt Reason"]]  # NEW: Feature7
                for _, hop in hops_df.iterrows():  # NEW: Feature7
                    addr_display = self._abbreviate_address(hop.get("label") or hop["address"], 10, 4)  # NEW: Feature7 — FIX2
                    hop_data.append([  # NEW: Feature7
                        Paragraph(addr_display,  # NEW: Feature7 — FIX2
                                  styles["SmallCode"]),  # NEW: Feature7
                        str(int(hop["depth"])),  # NEW: Feature7
                        hop.get("classification", ""),  # NEW: Feature7
                        f"{hop.get('eth_in', 0.0):.8f}",  # NEW: Feature7 — FIX1
                        f"{hop.get('eth_out', 0.0):.8f}",  # NEW: Feature7 — FIX1
                        Paragraph((hop.get("halt_reason") or "")[:60],  # NEW: Feature7
                                  styles["TinyNormal"]),  # NEW: Feature7
                    ])  # NEW: Feature7
                t3 = Table(hop_data,  # NEW: Feature7
                           colWidths=[1.9*inch, 0.5*inch, 1.2*inch, 1.0*inch, 1.0*inch, 1.3*inch])  # NEW: Feature7 — FIX3
                t3_style = self._tbl_style()  # NEW: Feature7 — FIX3
                t3_style.add("ROWPADDING", (0, 0), (-1, -1), 3)  # NEW: Feature7 — FIX3
                t3.setStyle(t3_style)  # NEW: Feature7 — FIX3
                story.append(t3)  # NEW: Feature7
                story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 4. Token flow summary ─────────────────────────────
            token_summary = summary.get("token_summary", {})  # NEW: Feature7
            if token_summary:  # NEW: Feature7
                story.append(Paragraph("Token Flow Summary (signal tokens)", h2))  # NEW: Feature7
                tk_data = [["Symbol", "Vol Out", "Vol In", "Txs"]]  # NEW: Feature7
                for sym, stats in sorted(token_summary.items(),  # NEW: Feature7
                                         key=lambda x: x[1]["volume_out"], reverse=True):  # NEW: Feature7
                    tk_data.append([sym,  # NEW: Feature7
                                    f"{stats['volume_out']:,.2f}",  # NEW: Feature7
                                    f"{stats['volume_in']:,.2f}",  # NEW: Feature7
                                    str(stats["tx_count"])])  # NEW: Feature7
                t4 = Table(tk_data, colWidths=[1.5*inch, 2*inch, 2*inch, 1*inch])  # NEW: Feature7
                t4.setStyle(self._tbl_style())  # NEW: Feature7
                story.append(t4)  # NEW: Feature7
                story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 5. Bridge events ──────────────────────────────────
            bridge_df = result.get("bridge_events", pd.DataFrame())  # NEW: Feature7
            if not bridge_df.empty:  # NEW: Feature7
                story.append(Paragraph("Cross-Chain Bridge Events", h2))  # NEW: Feature7
                br_data = [["Wallet", "Bridge", f"Amount ({token})", "Destination"]]  # NEW: Feature7
                for _, row in bridge_df.iterrows():  # NEW: Feature7
                    wallet_display = self._abbreviate_address(row.get("wallet", ""), 6, 4)  # NEW: Feature7 — FIX2
                    br_data.append([  # NEW: Feature7
                        wallet_display,  # NEW: Feature7 — FIX2
                        row.get("bridge_name", ""),  # NEW: Feature7
                        f"{row.get('amount_eth', 0.0):.8f}",  # NEW: Feature7 — FIX1
                        row.get("destination_chain", "").upper(),  # NEW: Feature7
                    ])  # NEW: Feature7
                t5 = Table(br_data, colWidths=[1.8*inch, 2.5*inch, 1.4*inch, 1*inch])  # NEW: Feature7 — FIX3
                t5.setStyle(self._tbl_style())  # NEW: Feature7
                story.append(t5)  # NEW: Feature7
                story.append(Spacer(1, 0.15*inch))  # NEW: Feature7

            # ── 6. Graph export notice ────────────────────────────
            graph_exports = result.get("graph_exports", [])  # NEW: Feature7
            if graph_exports:  # NEW: Feature7
                story.append(Paragraph("Graph Exports", h2))  # NEW: Feature7
                for p in graph_exports:  # NEW: Feature7
                    story.append(Paragraph(f"• {p}", normal))  # NEW: Feature7

            doc.build(story)  # NEW: Feature7
            manifest_path = self._write_export_manifest(  # NEW: ExportManifest
                path, "trace_pdf", result.get("chain"), seed  # NEW: ExportManifest
            )  # NEW: ExportManifest
            print(f"  [+] PDF report exported: {path}")  # NEW: Feature7
            print(f"  [+] Export digest manifest: {manifest_path}")  # NEW: ExportManifest
            return path  # NEW: Feature7

        except Exception as e:  # NEW: Feature7
            print(f"  [!!] PDF export (trace) failed: {e}")  # NEW: Feature7
            return ""  # NEW: Feature7


# ─────────────────────────────────────────────────────────────────
# MEMPOOL WATCHER — Feature 8                                     # NEW: Feature8
# Subscribes to pending transactions via WebSocket and fires      # NEW: Feature8
# alerts when a watched address appears as from/to.              # NEW: Feature8
# ─────────────────────────────────────────────────────────────────

class MempoolWatcher:  # NEW: Feature8
    """  # NEW: Feature8
    Monitors the Ethereum mempool via WebSocket for watched addresses.  # NEW: Feature8
    Blocking — run in a daemon thread for concurrent use.  # NEW: Feature8
    """  # NEW: Feature8

    BACKOFF_SEQUENCE = [5, 10, 20, 40, 60]   # seconds  # NEW: Feature8

    def __init__(self, wss_url: str, watchlist: list):  # NEW: Feature8
        self._wss_url  = wss_url  # NEW: Feature8
        self._watchset = {a.lower() for a in watchlist}  # O(1) lookup  # NEW: Feature8
        self._running  = False  # NEW: Feature8
        self._enricher = LabelEnricher()  # NEW: Feature8

    def add_to_watchlist(self, address: str):  # NEW: Feature8
        self._watchset.add(address.lower())  # NEW: Feature8

    def remove_from_watchlist(self, address: str):  # NEW: Feature8
        self._watchset.discard(address.lower())  # NEW: Feature8

    def stop(self):  # NEW: Feature8
        self._running = False  # NEW: Feature8

    def _format_alert(self, tx: dict, matched_address: str, direction: str) -> str:  # NEW: Feature8
        label_info = self.enricher.lookup(tx.get("to", "") or "")  # type: ignore  # NEW: Feature8
        to_label   = label_info.get("label") or tx.get("to", "")  # NEW: Feature8
        gas_gwei   = int(tx.get("gasPrice", 0) or 0) / 1e9  # NEW: Feature8
        value_eth  = int(tx.get("value", 0) or 0) / 1e18  # NEW: Feature8
        return (  # NEW: Feature8
            f"\n[MEMPOOL ALERT] {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"  # NEW: Feature8
            f"  Address  : {matched_address}  (direction: {direction.upper()})\n"  # NEW: Feature8
            f"  To       : {tx.get('to', '')}  ({to_label})\n"  # NEW: Feature8
            f"  Value    : {value_eth:.5f} ETH\n"  # NEW: Feature8
            f"  Gas Price: {gas_gwei:.1f} gwei\n"  # NEW: Feature8
            f"  Tx Hash  : {tx.get('hash', '')}\n"  # NEW: Feature8
            f"  Status   : PENDING"  # NEW: Feature8
        )  # NEW: Feature8

    @property  # NEW: Feature8
    def enricher(self) -> LabelEnricher:  # NEW: Feature8
        return self._enricher  # NEW: Feature8

    def _handle_tx(self, w3: Web3, tx_hash: str,  # NEW: Feature8
                   on_alert, log_file: "str | None"):  # NEW: Feature8
        try:  # NEW: Feature8
            tx = w3.eth.get_transaction(tx_hash)  # NEW: Feature8
            if not tx:  # NEW: Feature8
                return  # NEW: Feature8
            from_addr = (tx.get("from") or "").lower()  # NEW: Feature8
            to_addr   = (tx.get("to")   or "").lower()  # NEW: Feature8
            matched   = None  # NEW: Feature8
            direction = None  # NEW: Feature8
            if from_addr in self._watchset:  # NEW: Feature8
                matched, direction = from_addr, "from"  # NEW: Feature8
            elif to_addr in self._watchset:  # NEW: Feature8
                matched, direction = to_addr, "to"  # NEW: Feature8
            if not matched:  # NEW: Feature8
                return  # NEW: Feature8
            alert = self._format_alert(dict(tx), matched, direction)  # NEW: Feature8
            if on_alert:  # NEW: Feature8
                on_alert(dict(tx), matched, direction)  # NEW: Feature8
            else:  # NEW: Feature8
                print(alert)  # NEW: Feature8
            if log_file:  # NEW: Feature8
                try:  # NEW: Feature8
                    with open(log_file, "a") as f:  # NEW: Feature8
                        import json as _json  # NEW: Feature8
                        f.write(_json.dumps({  # NEW: Feature8
                            "ts": datetime.now(timezone.utc).isoformat(),  # NEW: Feature8
                            "matched": matched, "direction": direction,  # NEW: Feature8
                            "tx_hash": tx_hash,  # NEW: Feature8
                        }) + "\n")  # NEW: Feature8
                except Exception:  # NEW: Feature8
                    pass  # NEW: Feature8
        except Exception:  # NEW: Feature8
            pass  # NEW: Feature8

    def start(self, on_alert=None, log_file: str = None):  # NEW: Feature8
        """  # NEW: Feature8
        Blocking subscription loop. Reconnects with exponential backoff.  # NEW: Feature8
        Run in a daemon thread: threading.Thread(target=watcher.start, daemon=True).start()  # NEW: Feature8
        """  # NEW: Feature8
        self._running  = True  # NEW: Feature8
        attempt        = 0  # NEW: Feature8
        print(f"[MempoolWatcher] Starting on {self._wss_url[:40]}... "  # NEW: Feature8
              f"({len(self._watchset)} addresses)")  # NEW: Feature8

        while self._running:  # NEW: Feature8
            try:  # NEW: Feature8
                w3 = Web3(Web3.WebsocketProvider(  # NEW: Feature8
                    self._wss_url, websocket_timeout=60  # NEW: Feature8
                ))  # NEW: Feature8
                if not w3.is_connected():  # NEW: Feature8
                    raise ConnectionError("WebSocket did not connect")  # NEW: Feature8

                print("[MempoolWatcher] Connected. Subscribing to pending txs...")  # NEW: Feature8
                attempt = 0  # reset on successful connect  # NEW: Feature8

                sub = w3.eth.filter("pending")  # NEW: Feature8
                while self._running:  # NEW: Feature8
                    for tx_hash in sub.get_new_entries():  # NEW: Feature8
                        if not self._running:  # NEW: Feature8
                            break  # NEW: Feature8
                        self._handle_tx(w3, tx_hash.hex() if hasattr(tx_hash, "hex") else tx_hash,  # NEW: Feature8
                                        on_alert, log_file)  # NEW: Feature8
                    time.sleep(0.1)  # NEW: Feature8

            except Exception as e:  # NEW: Feature8
                if not self._running:  # NEW: Feature8
                    break  # NEW: Feature8
                wait = self.BACKOFF_SEQUENCE[min(attempt, len(self.BACKOFF_SEQUENCE) - 1)]  # NEW: Feature8
                print(f"[MempoolWatcher] Connection error (attempt {attempt + 1}): {e}")  # NEW: Feature8
                print(f"[MempoolWatcher] Reconnecting in {wait}s...")  # NEW: Feature8
                time.sleep(wait)  # NEW: Feature8
                attempt += 1  # NEW: Feature8

        print("[MempoolWatcher] Stopped.")  # NEW: Feature8


# ─────────────────────────────────────────────────────────────────
# WALLET INVESTIGATOR — MAIN CLASS
# ─────────────────────────────────────────────────────────────────

class WalletInvestigator:
    """
    Full-stack wallet investigation tool.
    Supports Ethereum and all Etherscan-compatible chains.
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
                f"No RPC URL found for chain '{chain}'. "
                f"Set {self.chain_cfg['rpc_env_var']} in your .env file."
            )

        self.w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 30}))
        if not self.w3.is_connected():
            raise ConnectionError(f"Cannot connect to {chain} node.")

        print(f"[+] Connected to {self.chain_cfg['explorer_name']}. "
              f"Latest block: {self.w3.eth.block_number:,}")

        self.etherscan       = EtherscanClient(api_key=etherscan_key, chain=chain)
        self.enricher        = ChainAwareLabelEnricher(w3=self.w3, chain=chain)  # NEW: ChainAwareLayer1Labels
        self.normalizer      = DataNormalizer()
        self.detector        = PatternDetector()
        self.grapher         = GraphBuilder()
        self.bridge_detector = BridgeDetector(source_chain=chain)

    # ── DATA COLLECTION ──────────────────────────────────────────

    def collect(self, address: str, start_block: int = 0) -> dict:
        addr = address.lower()
        print(f"\n[+] Collecting data for {addr[:12]}...")

        if start_block < 0:
            raise ValueError("start_block cannot be negative")

        end_block = self._retry_rpc_call(
            lambda: int(self.w3.eth.block_number),
            fallback=None,
            name="get_block_number",
        )
        self.history_start_block = start_block
        self.history_end_block = end_block

        raw_normal, normal_state = self.etherscan.get_normal_transactions_with_state(
            addr, start_block=start_block, end_block=end_block
        )
        raw_internal, internal_state = (
            self.etherscan.get_internal_transactions_with_state(
                addr, start_block=start_block, end_block=end_block
            )
        )
        history_retrieved_at = datetime.now(timezone.utc)
        raw_erc20    = self.etherscan.get_erc20_transfers(addr, start_block)

        normal   = self.normalizer.normal_txs(raw_normal, addr)
        internal = self.normalizer.internal_txs(raw_internal, addr)
        erc20    = self.normalizer.erc20_transfers(raw_erc20, addr)
        normal_state = _provider_state_with_record_validation(
            normal_state, normal, "normal"
        )
        internal_state = _provider_state_with_record_validation(
            internal_state, internal, "internal"
        )

        normal_marker = (
            "OK"
            if normal_state.status in {"available", "empty"}
            and normal_state.completeness == "complete"
            else "!!"
        )
        internal_marker = (
            "OK"
            if internal_state.status in {"available", "empty"}
            and internal_state.completeness == "complete"
            else "!!"
        )
        print(
            f"  [{normal_marker}] Normal txs   : {len(normal):,} "
            f"({normal_state.status}/{normal_state.completeness})"
        )
        print(
            f"  [{internal_marker}] Internal txs : {len(internal):,} "
            f"({internal_state.status}/{internal_state.completeness})"
        )
        print(f"  [OK] ERC-20 txs   : {len(erc20):,}")

        return {
            "normal": normal,
            "internal": internal,
            "erc20": erc20,
            "provider_states": {
                "normal_transactions": normal_state,
                "internal_transactions": internal_state,
            },
            "history_start_block": start_block,
            "history_end_block": end_block,
            "opening_balance_block": start_block,
            "history_retrieved_at": history_retrieved_at,
        }

    # ── IDENTITY LAYER ───────────────────────────────────────────

    def _retry_rpc_call(self, fn, fallback, max_retries=3, name="RPC call"):
        """Retry an RPC call with exponential backoff (1s, 2s). After max retries, use fallback."""
        retry_waits = [1, 2]  # Wait 1s after 1st attempt, 2s after 2nd attempt

        for attempt in range(max_retries):
            try:
                return fn()
            except Exception as e:
                if attempt < max_retries - 1:
                    wait_time = retry_waits[attempt]
                    print(f"    [!] {name} failed (attempt {attempt+1}/{max_retries}), retrying in {wait_time}s...")
                    time.sleep(wait_time)
                else:
                    print(f"    [!!] {name} failed after {max_retries} attempts — using fallback")
                    return fallback

    def get_identity(
        self,
        address: str,
        block_identifier: int | None = None,
        opening_block_identifier: int | None = None,
    ) -> dict:
        checksummed = Web3.to_checksum_address(address)
        target_block = (
            block_identifier
            if block_identifier is not None
            else getattr(self, "history_end_block", None)
        )

        balance_wei = self._retry_rpc_call(
            lambda: self.w3.eth.get_balance(
                checksummed, block_identifier=target_block
            ) if target_block is not None else self.w3.eth.get_balance(checksummed),
            fallback=None,
            name="get_balance"
        )
        balance_snapshot_block = target_block if balance_wei is not None else None
        balance_warning = None
        balance_error = None

        if balance_wei is None and target_block is not None:
            balance_wei = self._retry_rpc_call(
                lambda: self.w3.eth.get_balance(checksummed),
                fallback=None,
                name="get_latest_balance",
            )
            if balance_wei is not None:
                balance_warning = (
                    "RPC could not read the history end-block balance; latest "
                    "balance is shown without a matching block snapshot."
                )
        if balance_wei is None:
            balance_error = "RPC balance read failed; balance is unavailable."
        elif target_block is None:
            balance_warning = (
                "No fixed history end block was available; the balance was "
                "read at latest and is not a block-pinned snapshot."
            )

        balance = (
            float(self.w3.from_wei(balance_wei, "ether"))
            if balance_wei is not None else None
        )

        opening_balance_wei = None
        opening_balance_error = None
        if opening_block_identifier is not None:
            opening_balance_wei = self._retry_rpc_call(
                lambda: self.w3.eth.get_balance(
                    checksummed,
                    block_identifier=opening_block_identifier,
                ),
                fallback=None,
                name="get_opening_balance",
            )
            if opening_balance_wei is None:
                opening_balance_error = (
                    "RPC historical balance read failed; opening balance is "
                    "unavailable."
                )
        opening_balance = (
            float(self.w3.from_wei(opening_balance_wei, "ether"))
            if opening_balance_wei is not None else None
        )

        # Fetch nonce with retry logic
        nonce = self._retry_rpc_call(
            lambda: self.w3.eth.get_transaction_count(checksummed),
            fallback=0,
            name="get_transaction_count"
        )

        # Fetch code with retry logic
        code = self._retry_rpc_call(
            lambda: self.w3.eth.get_code(checksummed),
            fallback=b'',
            name="get_code"
        )

        is_contract = code != b'' and len(code) > 2
        label_info  = self.enricher.lookup(address)

        return {
            "address":     address.lower(),
            "balance_eth": balance,
            "balance_wei": str(balance_wei) if balance_wei is not None else None,
            "balance_status": (
                "available" if balance_wei is not None else "unavailable"
            ),
            "balance_snapshot_block": balance_snapshot_block,
            "balance_source": "rpc:eth_getBalance",
            "balance_retrieved_at": datetime.now(timezone.utc).isoformat(),
            "balance_warning": balance_warning,
            "balance_error": balance_error,
            "opening_balance_eth": opening_balance,
            "opening_balance_wei": (
                str(opening_balance_wei)
                if opening_balance_wei is not None else None
            ),
            "opening_balance_status": (
                "available"
                if opening_balance_wei is not None
                else "unavailable"
            ),
            "opening_balance_snapshot_block": (
                opening_block_identifier
                if opening_balance_wei is not None else None
            ),
            "opening_balance_source": (
                "rpc:eth_getBalance"
                if opening_block_identifier is not None else None
            ),
            "opening_balance_retrieved_at": (
                datetime.now(timezone.utc).isoformat()
                if opening_block_identifier is not None else None
            ),
            "opening_balance_error": opening_balance_error,
            "nonce":       nonce,
            "is_contract": is_contract,
            "label":       label_info.get("label"),
            "ens":         label_info.get("ens"),
            "category":    label_info.get("category"),
            "is_cex":      label_info.get("is_cex"),
            "is_mixer":    label_info.get("is_mixer"),
        }

    # ── VOLUME LAYER ─────────────────────────────────────────────

    def get_volume(self, address: str, data: dict,  # NEW: Feature3
                   oracle: "PriceOracle | None" = None) -> dict:  # NEW: Feature3
        addr     = address.lower()
        normal   = data["normal"]
        internal = data["internal"]
        erc20    = data["erc20"]
        successful_normal = _non_self_transfer_rows(
            _successful_transfer_rows(normal)
        )
        successful_internal = _non_self_transfer_rows(
            _successful_transfer_rows(internal)
        )

        result = {
            "eth_in":             0.0,
            "eth_out":            0.0,
            "eth_in_wei":         "0",
            "eth_out_wei":        "0",
            "internal_eth_in":    0.0,
            "internal_eth_out":   0.0,
            "internal_eth_in_wei": "0",
            "internal_eth_out_wei": "0",
            "total_tx_fees_eth":  0.0,
            "total_tx_fees_wei":  "0",
            "unique_tokens":      0,
            "first_seen":         None,
            "last_seen":          None,
            "active_days":        0,
            "usd_valuation_basis": (
                "Per-transaction ETH spot prices at each transaction timestamp "
                "(DefiLlama); aggregate covers the reported transaction times."
            ),
            "usd_valuation_status": "not_requested" if oracle is None else "unavailable",
            "usd_valuation_time_range": None,
        }

        if not normal.empty:
            eth_in_wei = sum(_wei_series(
                _direction_rows(successful_normal, "in"),
                "value_wei",
                "value_eth",
            ))
            eth_out_wei = sum(_wei_series(
                _direction_rows(successful_normal, "out"),
                "value_wei",
                "value_eth",
            ))
            fee_rows = normal[normal["from"] == addr]
            tx_fees_wei = sum(_wei_series(
                fee_rows,
                "txFee_wei",
                "txFee_eth",
            ))
            result["eth_in_wei"] = str(eth_in_wei)
            result["eth_out_wei"] = str(eth_out_wei)
            result["eth_in"] = float(_wei_to_eth(eth_in_wei))
            result["eth_out"] = float(_wei_to_eth(eth_out_wei))
            result["total_tx_fees_wei"] = str(tx_fees_wei)
            result["total_tx_fees_eth"] = float(_wei_to_eth(tx_fees_wei))
            result["first_seen"]        = normal["timeStamp"].min()
            result["last_seen"]         = normal["timeStamp"].max()
            result["usd_valuation_time_range"] = {
                "first_transaction": result["first_seen"].isoformat(),
                "last_transaction": result["last_seen"].isoformat(),
            }
            result["active_days"]       = (
                result["last_seen"] - result["first_seen"]
            ).days if result["first_seen"] else 0

        if not internal.empty:
            internal_in_wei = sum(_wei_series(
                _direction_rows(successful_internal, "in"),
                "value_wei",
                "value_eth",
            ))
            internal_out_wei = sum(_wei_series(
                _direction_rows(successful_internal, "out"),
                "value_wei",
                "value_eth",
            ))
            result["internal_eth_in_wei"] = str(internal_in_wei)
            result["internal_eth_out_wei"] = str(internal_out_wei)
            result["internal_eth_in"] = float(_wei_to_eth(internal_in_wei))
            result["internal_eth_out"] = float(_wei_to_eth(internal_out_wei))

        if not erc20.empty:
            result["unique_tokens"] = erc20["tokenSymbol"].nunique()

        # NEW: Feature3 — USD enrichment if oracle provided and usd_value col present
        if oracle is not None and "usd_value" in successful_normal.columns:
            usd_complete = True
            for direction, key in (("in", "eth_in_usd"), ("out", "eth_out_usd")):
                rows = _direction_rows(successful_normal, direction)
                if rows.empty:
                    result[key] = 0.0
                elif rows["usd_value"].notna().all():
                    result[key] = float(rows["usd_value"].sum())
                else:
                    result[key] = None
                    usd_complete = False
            result["usd_valuation_status"] = (
                "available" if usd_complete else "partial"
            )

        states = data.get("provider_states", {})
        normal_state = states.get("normal_transactions")
        internal_state = states.get("internal_transactions")
        state_dict = {
            name: (
                state.to_dict() if hasattr(state, "to_dict")
                else state if isinstance(state, dict) else None
            )
            for name, state in (
                ("normal_transactions", normal_state),
                ("internal_transactions", internal_state),
            )
        }
        normal_unavailable = (
            state_dict["normal_transactions"] is None and normal.empty
        ) or (
            state_dict["normal_transactions"] is not None
            and state_dict["normal_transactions"].get("status")
            not in {"available", "empty"}
        )
        internal_unavailable = (
            state_dict["internal_transactions"] is None and internal.empty
        ) or (
            state_dict["internal_transactions"] is not None
            and state_dict["internal_transactions"].get("status")
            not in {"available", "empty"}
        )
        unavailable = normal_unavailable or internal_unavailable
        partial = any(
            state is None or state.get("completeness") != "complete"
            for state in state_dict.values()
        )
        result["status"] = (
            "unavailable" if unavailable
            else "partial" if partial
            else "complete"
        )
        if normal_unavailable:
            result["eth_in"] = None
            result["eth_out"] = None
            result["eth_in_wei"] = None
            result["eth_out_wei"] = None
            result["eth_in_usd"] = None
            result["eth_out_usd"] = None
            result["total_tx_fees_eth"] = None
            result["total_tx_fees_wei"] = None
        if internal_unavailable:
            result["internal_eth_in"] = None
            result["internal_eth_out"] = None
            result["internal_eth_in_wei"] = None
            result["internal_eth_out_wei"] = None

        return result

    # ── BALANCE SHEET ────────────────────────────────────────────

    def get_balance_sheet(self, address: str, data: dict,  # NEW: Feature3
                          counterparties: pd.DataFrame,
                          identity: dict,
                          oracle: "PriceOracle | None" = None) -> dict:  # NEW: Feature3
        """
        ETH reconciliation balance sheet.

        Reports bounded native-ETH movement and the residual against opening
        and closing snapshots; the residual is diagnostic, not proof of a gap.

        Categories
        ----------
        total_received      : ETH in (normal + internal)
        to_known_cex        : ETH sent to labelled exchange addresses
        to_known_defi       : ETH sent to labelled DeFi contracts
        to_known_bridge     : ETH sent to labelled bridge contracts
        to_known_mixer      : ETH sent to labelled mixer addresses
        to_unknown          : ETH sent to addresses with no label
        fees_paid           : gas fees spent
        opening_balance    : RPC snapshot at the requested history start block
        current_balance     : live on-chain balance
        reconciliation_residual: opening + inflows - outflows - fees - closing
        known_destination_share_pct: recognized outflows divided by inflows
        accounted_pct       : legacy alias for known_destination_share_pct
        """
        addr   = address.lower()
        normal = data["normal"]
        internal = _deduplicated_internal_transfers(normal, data["internal"])
        successful_normal = _non_self_transfer_rows(
            _successful_transfer_rows(normal)
        )
        successful_internal = _non_self_transfer_rows(
            _successful_transfer_rows(internal)
        )

        normal_in_wei = sum(_wei_series(
            _direction_rows(successful_normal, "in"),
            "value_wei",
            "value_eth",
        ))
        internal_in_wei = sum(_wei_series(
            _direction_rows(successful_internal, "in"),
            "value_wei",
            "value_eth",
        ))
        normal_out = _direction_rows(successful_normal, "out")
        internal_out = _direction_rows(successful_internal, "out")
        normal_out_wei = sum(_wei_series(
            normal_out,
            "value_wei",
            "value_eth",
        ))
        internal_out_wei = sum(_wei_series(
            internal_out,
            "value_wei",
            "value_eth",
        ))
        total_received_wei = normal_in_wei + internal_in_wei
        total_outflows_wei = normal_out_wei + internal_out_wei
        total_received = float(_wei_to_eth(total_received_wei))

        fee_rows = (
            normal[normal["from"] == addr]
            if not normal.empty and "from" in normal.columns
            else normal.iloc[0:0]
        )
        fees_paid_wei = sum(_wei_series(
            fee_rows,
            "txFee_wei",
            "txFee_eth",
        ))
        fees_paid = float(_wei_to_eth(fees_paid_wei))

        current_balance = identity.get("balance_eth")
        current_balance_wei = identity.get("balance_wei")
        if current_balance_wei is None:
            current_balance_wei = _eth_to_wei(current_balance)
        else:
            current_balance_wei = int(current_balance_wei)
        if identity.get("balance_status") == "unavailable":
            current_balance = None
            current_balance_wei = None

        opening_balance = identity.get("opening_balance_eth")
        opening_balance_wei = identity.get("opening_balance_wei")
        if opening_balance_wei is None:
            opening_balance_wei = _eth_to_wei(opening_balance)
        else:
            opening_balance_wei = int(opening_balance_wei)
        opening_balance_status = identity.get(
            "opening_balance_status",
            "available" if opening_balance_wei is not None else "unavailable",
        )
        if opening_balance_status != "available":
            opening_balance = None
            opening_balance_wei = None

        # Categorise outflows using counterparty label data
        cat_map = {}
        if not counterparties.empty and "address_category" in counterparties.columns:
            cat_map = dict(zip(
                counterparties["address"].str.lower(),
                counterparties["address_category"].fillna("unknown"),
            ))
        category_wei = {
            "cex": 0,
            "defi": 0,
            "bridge": 0,
            "mixer": 0,
            "high_risk": 0,
            "unknown": 0,
        }
        for outflows in (normal_out, internal_out):
            for _, transfer in outflows.iterrows():
                recipient = str(
                    transfer.get("movement_to", transfer.get("to", ""))
                ).lower()
                category = cat_map.get(recipient, "unknown")
                if category not in category_wei:
                    category = "unknown"
                category_wei[category] += _wei_from_row(
                    transfer, "value_wei", "value_eth"
                )

        recipient_addresses = set()
        for outflows in (normal_out, internal_out):
            for _, transfer in outflows.iterrows():
                if _wei_from_row(transfer, "value_wei", "value_eth") <= 0:
                    continue
                recipient = str(
                    transfer.get("movement_to", transfer.get("to", ""))
                ).lower()
                if recipient and recipient != addr:
                    recipient_addresses.add(recipient)
        label_map = {}
        if not counterparties.empty and "address" in counterparties.columns:
            label_column = (
                "address_label"
                if "address_label" in counterparties.columns
                else None
            )
            if label_column:
                label_map = dict(zip(
                    counterparties["address"].str.lower(),
                    counterparties[label_column],
                ))
        labeled_recipient_addresses = {
            recipient
            for recipient in recipient_addresses
            if label_map.get(recipient)
            and str(label_map[recipient]).strip().lower() != recipient
        }
        recipient_label_coverage_pct = (
            len(labeled_recipient_addresses) / len(recipient_addresses) * 100
            if recipient_addresses else None
        )

        to_cex = float(_wei_to_eth(category_wei["cex"]))
        to_defi = float(_wei_to_eth(category_wei["defi"]))
        to_bridge = float(_wei_to_eth(category_wei["bridge"]))
        to_mixer = float(_wei_to_eth(category_wei["mixer"]))
        to_high_risk = float(_wei_to_eth(category_wei["high_risk"]))
        to_unknown = float(_wei_to_eth(category_wei["unknown"]))
        total_outflows = float(_wei_to_eth(total_outflows_wei))

        if (
            opening_balance_wei is not None
            and current_balance_wei is not None
        ):
            residual_wei = (
                opening_balance_wei
                + total_received_wei
                - total_outflows_wei
                - fees_paid_wei
                - current_balance_wei
            )
            residual = float(_wei_to_eth(residual_wei))
        else:
            residual_wei = None
            residual = None
        known_destination_share_pct = (
            float(
                Decimal(
                    category_wei["cex"]
                    + category_wei["defi"]
                    + category_wei["bridge"]
                    + category_wei["mixer"]
                )
                / Decimal(total_received_wei)
                * Decimal(100)
            )
            if total_received_wei > 0 else None
        )

        result = {
            "total_received":  total_received,
            "total_received_wei": str(total_received_wei),
            "normal_outflows": float(_wei_to_eth(normal_out_wei)),
            "normal_outflows_wei": str(normal_out_wei),
            "internal_outflows": float(_wei_to_eth(internal_out_wei)),
            "internal_outflows_wei": str(internal_out_wei),
            "total_outflows": total_outflows,
            "total_outflows_wei": str(total_outflows_wei),
            "to_known_cex":    to_cex,
            "to_known_cex_wei": str(category_wei["cex"]),
            "to_known_defi":   to_defi,
            "to_known_defi_wei": str(category_wei["defi"]),
            "to_known_bridge": to_bridge,
            "to_known_bridge_wei": str(category_wei["bridge"]),
            "to_known_mixer":  to_mixer,
            "to_known_mixer_wei": str(category_wei["mixer"]),
            "to_known_high_risk": to_high_risk,
            "to_known_high_risk_wei": str(category_wei["high_risk"]),
            "to_unknown":      to_unknown,
            "to_unknown_wei": str(category_wei["unknown"]),
            "recipient_addresses_total": len(recipient_addresses),
            "labeled_recipient_addresses": len(labeled_recipient_addresses),
            "recipient_label_coverage_pct": recipient_label_coverage_pct,
            "recipient_label_coverage_basis": (
                "Unique nonzero successful native-ETH destinations in fetched "
                "normal and internal history."
            ),
            "fees_paid":       fees_paid,
            "fees_paid_wei": str(fees_paid_wei),
            "opening_balance_eth": opening_balance,
            "opening_balance_wei": (
                str(opening_balance_wei)
                if opening_balance_wei is not None else None
            ),
            "opening_balance_status": opening_balance_status,
            "current_balance": current_balance,
            "current_balance_wei": (
                str(current_balance_wei)
                if current_balance_wei is not None else None
            ),
            "reconciliation_residual": residual,
            "reconciliation_residual_wei": (
                str(residual_wei) if residual_wei is not None else None
            ),
            "unaccounted":     residual,
            "known_destination_share_pct": known_destination_share_pct,
            "accounted_pct":   known_destination_share_pct,
            "usd_valuation_basis": (
                "Balance-sheet ETH amounts converted at the ETH spot price "
                "for the latest successful native-ETH movement timestamp; "
                "an estimate, not a transaction-time valuation."
            ),
            "usd_valuation_timestamp": None,
            "usd_valuation_source": "DefiLlama" if oracle is not None else None,
            "usd_valuation_status": (
                "not_requested" if oracle is None else "unavailable"
            ),
        }

        # NEW: BalanceSheetFetchCompleteness
        provider_states = data.get("provider_states", {})
        provider_state_dicts = {
            name: state.to_dict() if hasattr(state, "to_dict") else dict(state)
            for name, state in provider_states.items()
        }
        history_start = data.get("history_start_block")
        history_end = data.get("history_end_block")
        history_retrieved_at = data.get("history_retrieved_at")
        expected_sources = ("normal_transactions", "internal_transactions")
        source_states = [provider_state_dicts.get(name) for name in expected_sources]
        unavailable_source = any(
            state is None
            or state.get("status") not in {"available", "empty"}
            for state in source_states
        )
        incomplete_source = unavailable_source or any(
            state.get("completeness") != "complete"
            for state in source_states if state is not None
        )
        balance_unavailable = (
            identity.get("balance_status") == "unavailable"
            or current_balance_wei is None
        )
        opening_balance_unavailable = (
            opening_balance_status != "available"
            or opening_balance_wei is None
        )
        end_balance_pinned = (
            history_end is not None
            and identity.get("balance_snapshot_block") == history_end
        )
        opening_balance_pinned = (
            history_start is not None
            and identity.get("opening_balance_snapshot_block") == history_start
        )
        if unavailable_source or balance_unavailable:
            reconciliation_status = "unavailable"
        elif (
            incomplete_source
            or opening_balance_unavailable
            or not end_balance_pinned
            or not opening_balance_pinned
            or residual_wei is None
        ):
            reconciliation_status = "partial"
        elif residual_wei == 0:
            reconciliation_status = "reconciled"
        else:
            reconciliation_status = "partial"
        metadata = BalanceSheetMetadata(
            status=reconciliation_status,
            reconciliation_status=reconciliation_status,
            coverage={
                "start_block": history_start,
                "end_block": history_end,
                "opening_balance_block": identity.get(
                    "opening_balance_snapshot_block"
                ),
                "balance_snapshot_block": identity.get("balance_snapshot_block"),
                "opening_balance_status": opening_balance_status,
            },
            completeness={
                "normal_transactions": provider_state_dicts.get(
                    "normal_transactions"
                ),
                "internal_transactions": provider_state_dicts.get(
                    "internal_transactions"
                ),
                "history_status": "partial" if incomplete_source else "complete",
            },
            provenance={
                "source": (
                    "Etherscan account/txlist + account/txlistinternal; "
                    "RPC eth_getBalance"
                ),
                "retrieved_at": (
                    history_retrieved_at.isoformat()
                    if hasattr(history_retrieved_at, "isoformat")
                    else history_retrieved_at
                ),
                "balance_source": identity.get("balance_source"),
                "balance_retrieved_at": identity.get("balance_retrieved_at"),
                "opening_balance_source": identity.get(
                    "opening_balance_source"
                ),
                "opening_balance_retrieved_at": identity.get(
                    "opening_balance_retrieved_at"
                ),
            },
            residual_scope_note=(
                "Residual may include ETH absent from txlist and txlistinternal, "
                "including validator withdrawals, block rewards, and "
                "self-destruct payouts; those endpoints are not queried here."
            ),
            asset_scope_note=(
                "WETH wrap/unwrap is shown only as native ETH sent to or received "
                "from the WETH contract; no token ledger is included."
            ),
        ).to_dict()
        result.update(metadata)

        # Missing sources and balances must not become success-shaped zeroes.
        if unavailable_source:
            for key in (
                "total_received", "to_known_cex", "to_known_defi",
                "to_known_bridge", "to_known_mixer", "to_known_high_risk",
                "to_unknown",
                "accounted_pct", "known_destination_share_pct",
                "recipient_addresses_total", "labeled_recipient_addresses",
                "recipient_label_coverage_pct",
                "normal_outflows", "normal_outflows_wei",
                "internal_outflows", "internal_outflows_wei",
                "total_outflows", "total_outflows_wei",
                "total_received_wei", "to_known_cex_wei",
                "to_known_defi_wei", "to_known_bridge_wei",
                "to_known_mixer_wei", "to_known_high_risk_wei",
                "to_unknown_wei",
            ):
                result[key] = None
            if any(
                state is None
                or state.get("status") not in {"available", "empty"}
                for state in source_states[:1]
            ):
                result["fees_paid"] = None
            result["unaccounted"] = None
            result["reconciliation_residual"] = None
            result["reconciliation_residual_wei"] = None
            result["fees_paid_wei"] = (
                None if result["fees_paid"] is None else result["fees_paid_wei"]
            )
        elif current_balance_wei is None or opening_balance_unavailable:
            result["unaccounted"] = None
            result["reconciliation_residual"] = None
            result["reconciliation_residual_wei"] = None
        elif incomplete_source or not end_balance_pinned or not opening_balance_pinned:
            result["unaccounted"] = None
            result["reconciliation_residual"] = None
            result["reconciliation_residual_wei"] = None

        # NEW: Feature3 — compute USD equivalents using spot price at last tx
        successful_times = [
            frame["timeStamp"].max()
            for frame in (successful_normal, successful_internal)
            if not frame.empty and "timeStamp" in frame.columns
        ]
        price_timestamp = max(successful_times) if successful_times else None
        if price_timestamp is not None:
            result["usd_valuation_timestamp"] = price_timestamp.isoformat()
        if oracle is not None and price_timestamp is not None:
            try:  # NEW: Feature3
                eth_price = oracle.get_eth_price(price_timestamp)
                if eth_price:  # NEW: Feature3
                    for key in ("total_received", "to_known_cex", "to_known_defi",  # NEW: Feature3
                                "to_known_bridge", "to_known_mixer",
                                "to_known_high_risk", "to_unknown",  # NEW: Feature3
                                "normal_outflows", "internal_outflows",
                                "total_outflows", "fees_paid",
                                "opening_balance_eth", "current_balance",
                                "reconciliation_residual", "unaccounted"):
                        result[f"{key}_usd"] = (  # NEW: Feature3
                            result[key] * eth_price  # NEW: Feature3
                            if result[key] is not None else None  # NEW: Feature3
                        )  # NEW: Feature3
                    result["usd_valuation_status"] = "available"
            except Exception:  # NEW: Feature3
                pass  # NEW: Feature3

        return result

    # ── COUNTERPARTY LAYER ───────────────────────────────────────

    def get_counterparties(self, address: str, data: dict) -> pd.DataFrame:
        """
        Build native-ETH counterparties from successful normal and internal
        movements, retaining call-target and ERC-20 interaction counts.
        """
        addr = address.lower()
        normal = data["normal"]
        internal = _deduplicated_internal_transfers(
            normal, data.get("internal", pd.DataFrame())
        )
        movement_frames = []

        for frame in (normal, internal):
            if frame.empty:
                continue
            transfers = _non_self_transfer_rows(
                _successful_transfer_rows(frame)
            )
            if transfers.empty:
                continue
            recipient_col = (
                "movement_to" if "movement_to" in transfers.columns else "to"
            )
            values_wei = _wei_series(transfers, "value_wei", "value_eth")
            outgoing = transfers[
                (transfers["from"] == addr)
                & (transfers[recipient_col] != "")
            ].copy()
            if not outgoing.empty:
                outgoing["address"] = outgoing[recipient_col].str.lower()
                outgoing["eth_sent_wei"] = values_wei.loc[outgoing.index]
                outgoing["eth_received_wei"] = 0
                outgoing["sent_count"] = (
                    outgoing["eth_sent_wei"].map(int) > 0
                ).astype(int)
                outgoing["recv_count"] = 0
                outgoing["ts"] = outgoing["timeStamp"]
                movement_frames.append(outgoing[[
                    "address", "eth_sent_wei", "eth_received_wei",
                    "sent_count", "recv_count", "ts",
                ]])

            incoming = transfers[
                (transfers["to"] == addr) & (transfers["from"] != "")
            ].copy()
            if not incoming.empty:
                incoming["address"] = incoming["from"].str.lower()
                incoming["eth_received_wei"] = values_wei.loc[incoming.index]
                incoming["eth_sent_wei"] = 0
                incoming["recv_count"] = (
                    incoming["eth_received_wei"].map(int) > 0
                ).astype(int)
                incoming["sent_count"] = 0
                incoming["ts"] = incoming["timeStamp"]
                movement_frames.append(incoming[[
                    "address", "eth_sent_wei", "eth_received_wei",
                    "sent_count", "recv_count", "ts",
                ]])

        if movement_frames:
            combined = pd.concat(movement_frames, ignore_index=True)
            agg = combined.groupby("address").agg(
                eth_sent_wei=("eth_sent_wei", "sum"),
                eth_received_wei=("eth_received_wei", "sum"),
                sent_count=("sent_count", "sum"),
                recv_count=("recv_count", "sum"),
                first_seen=("ts", "min"),
                last_seen=("ts", "max"),
            ).reset_index()
        else:
            agg = pd.DataFrame(columns=[
                "address", "eth_sent_wei", "eth_received_wei",
                "sent_count", "recv_count", "first_seen", "last_seen",
            ])

        if (
            not normal.empty
            and "is_contract_call" in normal.columns
            and {"from", "to"}.issubset(normal.columns)
        ):
            calls = _successful_transfer_rows(normal)
            calls = calls[
                (calls["from"] == addr)
                & (calls["to"] != "")
                & (calls["is_contract_call"] == 1)
            ]
            call_targets = (
                calls.groupby("to").size().rename("call_target_count")
                .rename_axis("address").reset_index()
            )
            call_targets["address"] = call_targets["address"].str.lower()
            agg = agg.merge(call_targets, on="address", how="outer")
        else:
            agg["call_target_count"] = 0

        erc20 = data.get("erc20", pd.DataFrame())
        if not erc20.empty:
            token_peers = pd.concat([
                erc20[erc20["from"] == addr]["to"],
                erc20[erc20["to"] == addr]["from"],
            ]).value_counts().rename("token_interactions").reset_index()
            token_peers.columns = ["address", "token_interactions"]
            token_peers["address"] = token_peers["address"].str.lower()
            agg = agg.merge(token_peers, on="address", how="outer")
        else:
            agg["token_interactions"] = 0

        if agg.empty:
            return agg
        for column in (
            "eth_sent_wei", "eth_received_wei", "sent_count",
            "recv_count", "call_target_count", "token_interactions",
        ):
            if column not in agg.columns:
                agg[column] = 0
            agg[column] = agg[column].map(
                lambda value: 0 if pd.isna(value) else int(value)
            )
        agg["eth_sent"] = agg["eth_sent_wei"].map(
            lambda value: float(_wei_to_eth(value))
        )
        agg["eth_received"] = agg["eth_received_wei"].map(
            lambda value: float(_wei_to_eth(value))
        )
        agg["total_interactions"] = (
            np.maximum(agg["sent_count"], agg["call_target_count"])
            + agg["recv_count"]
            + agg["token_interactions"]
        )
        agg["net_flow_wei"] = agg["eth_received_wei"] - agg["eth_sent_wei"]
        agg["net_flow_eth"] = agg["eth_received"] - agg["eth_sent"]
        agg["is_bidirectional"] = (
            (agg["sent_count"] > 0) & (agg["recv_count"] > 0)
        )

        agg = self.enricher.enrich_df(agg, "address")
        return agg.sort_values(
            "total_interactions", ascending=False
        ).reset_index(drop=True)

    # ── RISK FLAGS ───────────────────────────────────────────────

    def get_risk_flags(self, address: str, data: dict,
                       identity: dict, counterparties: pd.DataFrame) -> list[dict]:
        flags  = []
        normal = data["normal"]
        addr   = address.lower()

        def flag(rule, severity, evidence):
            flags.append({"rule": rule, "severity": severity, "evidence": evidence})

        if identity["nonce"] <= 3:
            flag("LOW_NONCE", "medium",
                 f"Nonce={identity['nonce']} — wallet has sent very few transactions")

        if not counterparties.empty and "address_is_mixer" in counterparties.columns:
            mixer_cps = counterparties[counterparties["address_is_mixer"] == True]
            if not mixer_cps.empty:
                for _, row in mixer_cps.iterrows():
                    flag("MIXER_INTERACTION", "high",
                         f"Direct interaction with {row.get('address_label', row['address'])}")

        internal = data.get("internal", pd.DataFrame())
        if not internal.empty:
            mixer_addresses = {
                a.lower()
                for a, info in get_known_labels_for_chain(self.chain).items()  # NEW: ChainAwareLayer1Labels
                if info.get("category") == "mixer"
            }
            internal_from = internal["from"].str.lower()
            internal_to   = internal["to"].str.lower()

            matched_internal = internal[
                internal_from.isin(mixer_addresses) |
                internal_to.isin(mixer_addresses)
            ]

            if not matched_internal.empty:
                for _, row in matched_internal.iterrows():
                    addr_matched = (
                        row["from"] if row["from"].lower() in mixer_addresses
                        else row["to"]
                    )
                    label     = get_known_label(addr_matched, self.chain).get("label", addr_matched)  # NEW: ChainAwareLayer1Labels
                    direction = "received from" if row["direction"] == "in" else "sent to"
                    flag(
                        "MIXER_INTERACTION_INTERNAL", "high",
                        f"Internal tx {direction} {label} "
                        f"— {row['value_eth']:.5f} ETH "
                        f"on {str(row['timeStamp'])[:10]} "
                        f"(missed by normal tx scan)"
                    )

        bursts = self.detector.detect_bursts(normal, window_minutes=60, threshold=8)
        if not bursts.empty:
            top = bursts.iloc[0]
            flag("TRANSACTION_BURST", "medium",
                 f"{top['tx_count']} txs in 60-min window starting {top['window_start']}")

        if not counterparties.empty:
            funders = counterparties[counterparties["eth_received"] > 0]
            if len(funders) == 1:
                flag("SINGLE_FUNDER", "medium",
                     f"All ETH received from one address: {funders.iloc[0]['address']}")

        if not normal.empty:
            valid_transfers = _non_self_transfer_rows(
                _successful_transfer_rows(normal)
            )
            eth_in = _sum_wei_as_eth(
                _direction_rows(valid_transfers, "in"),
                "value_wei",
                "value_eth",
            )
            eth_out = _sum_wei_as_eth(
                _direction_rows(valid_transfers, "out"),
                "value_wei",
                "value_eth",
            )
            if eth_in > 0 and eth_out > 0:
                passthrough_ratio = min(eth_in, eth_out) / max(eth_in, eth_out)
                if passthrough_ratio > 0.85 and identity["nonce"] < 20:
                    flag("PASSTHROUGH_PATTERN", "high",
                         f"In={eth_in:.5f} ETH, Out={eth_out:.5f} ETH — "
                         f"{passthrough_ratio*100:.1f}% forwarded with low nonce")

        intervals = self.detector.compute_intervals(normal)
        if intervals.get("likely_automated"):
            flag("LIKELY_AUTOMATED", "medium",
                 f"Median interval between txs = {intervals['median_seconds']:.1f}s")

        tod = self.detector.time_of_day_profile(normal)
        if tod.get("concentration", 0) > 0.5:
            peak = tod.get("peak_hour_utc", 0)
            flag("CONCENTRATED_TIMING", "medium",
                 f"Concentration={tod['concentration']:.2f} — {tod.get('active_hours',[])} active UTC hours. "
                 f"Peak at {peak:02d}:00 UTC (likely tz ~UTC{'+' if tod.get('likely_tz_offset',0)>=0 else ''}{tod.get('likely_tz_offset',0)})")

        # NEW: Feature2 — OFAC SDN sanctions screening
        try:  # NEW: Feature2
            sc      = SanctionsChecker()  # NEW: Feature2
            hit     = sc.is_sanctioned(addr)  # NEW: Feature2
            if hit["hit"]:  # NEW: Feature2
                flag("SANCTIONS_HIT", "critical",  # NEW: Feature2
                     f"Address is directly on OFAC SDN list: "  # NEW: Feature2
                     f"{hit['entity']} (program: {hit['program']})")  # NEW: Feature2
            if not counterparties.empty:  # NEW: Feature2
                for _, cp in counterparties.iterrows():  # NEW: Feature2
                    cp_hit = sc.is_sanctioned(cp["address"])  # NEW: Feature2
                    if cp_hit["hit"]:  # NEW: Feature2
                        flag("SANCTIONS_PROXIMITY", "high",  # NEW: Feature2
                             f"Counterparty {cp['address']} is on OFAC SDN: "  # NEW: Feature2
                             f"{cp_hit['entity']} (program: {cp_hit['program']})")  # NEW: Feature2
        except Exception as e:  # NEW: Feature2
            print(f"  [!!] Sanctions check failed: {e} — skipping")  # NEW: Feature2

        return flags

    # ── CHECKPOINT CLEANUP ───────────────────────────────────────  # NEW: Checkpoint cleanup

    def _cleanup_checkpoints(self):  # NEW: Checkpoint cleanup
        """Remove all checkpoint files after successful investigation.  # NEW: Checkpoint cleanup
        Checkpoints are only needed as crash recovery during long fetches.  # NEW: Checkpoint cleanup
        """  # NEW: Checkpoint cleanup
        if not os.path.exists(_CHECKPOINT_DIR):  # NEW: Checkpoint cleanup
            return  # NEW: Checkpoint cleanup
        try:  # NEW: Checkpoint cleanup
            for f in os.listdir(_CHECKPOINT_DIR):  # NEW: Checkpoint cleanup
                if f.startswith("checkpoint_") and f.endswith(".csv"):  # NEW: Checkpoint cleanup
                    try:  # NEW: Checkpoint cleanup
                        os.remove(os.path.join(_CHECKPOINT_DIR, f))  # NEW: Checkpoint cleanup
                    except Exception:  # NEW: Checkpoint cleanup
                        pass  # NEW: Checkpoint cleanup
            print("  [✓] Checkpoint files cleaned up.")  # NEW: Checkpoint cleanup
        except Exception:  # NEW: Checkpoint cleanup
            pass  # NEW: Checkpoint cleanup

    # ── MAIN INVESTIGATE METHOD ──────────────────────────────────

    def investigate(self, address: str, start_block: int = 0,  # NEW: Feature3 Feature7
                    enrich_usd: bool = False,  # NEW: Feature3
                    export_pdf: bool = False) -> dict:  # NEW: Feature7
        print(f"\n{'='*60}")
        print(f"  INVESTIGATING: {address}")
        print(f"  Chain: {self.chain.upper()} ({self.chain_cfg['native_token']})")
        print(f"{'='*60}")

        # NEW: Checkpoint cleanup — check disk space before starting fetch
        free_gb = shutil.disk_usage(_SCRIPT_DIR).free / (1024**3)  # NEW: Checkpoint cleanup
        if free_gb < 5.0:  # NEW: Checkpoint cleanup
            raise RuntimeError(  # NEW: Checkpoint cleanup
                f"Insufficient disk space: {free_gb:.1f}GB free. "  # NEW: Checkpoint cleanup
                f"Need at least 5GB. Run: rm -rf {_CHECKPOINT_DIR}/* to free space."  # NEW: Checkpoint cleanup
            )  # NEW: Checkpoint cleanup
        print(f"  [✓] Disk space check: {free_gb:.1f}GB available")  # NEW: Checkpoint cleanup

        data           = self.collect(address, start_block)

        # NEW: Feature3 — optional USD enrichment via DefiLlama
        oracle = None  # NEW: Feature3
        if enrich_usd:  # NEW: Feature3
            try:  # NEW: Feature3
                print("[+] Enriching transactions with USD prices (DefiLlama)...")  # NEW: Feature3
                oracle           = PriceOracle()  # NEW: Feature3
                data["normal"]   = oracle.enrich_normal_txs(data["normal"])  # NEW: Feature3
                data["erc20"]    = oracle.enrich_erc20_txs(data["erc20"])  # NEW: Feature3
            except Exception as e:  # NEW: Feature3
                print(f"  [!!] USD enrichment failed: {e} — continuing without USD data")  # NEW: Feature3
                oracle = None  # NEW: Feature3

        print("\n[+] Building identity profile...")
        try:
            identity = self.get_identity(
                address,
                block_identifier=data.get("history_end_block"),
                opening_block_identifier=data.get("opening_balance_block"),
            )
        except Exception as e:
            print(f"  [!!] Identity profile build failed: {e} — using defaults")
            identity = {
                "address":     address.lower(),
                "balance_eth": None,
                "balance_wei": None,
                "balance_status": "unavailable",
                "balance_snapshot_block": None,
                "balance_source": "rpc:eth_getBalance",
                "balance_retrieved_at": datetime.now(timezone.utc).isoformat(),
                "balance_warning": None,
                "balance_error": f"RPC identity read failed: {e}",
                "opening_balance_eth": None,
                "opening_balance_wei": None,
                "opening_balance_status": "unavailable",
                "opening_balance_snapshot_block": None,
                "opening_balance_source": "rpc:eth_getBalance",
                "opening_balance_retrieved_at": None,
                "opening_balance_error": f"RPC identity read failed: {e}",
                "nonce":       0,
                "is_contract": False,
                "label":       None,
                "ens":         None,
                "category":    None,
                "is_cex":      False,
                "is_mixer":    False,
            }

        print("[+] Computing volume metrics...")
        volume         = self.get_volume(address, data, oracle=oracle)  # NEW: Feature3
        print("[+] Extracting counterparties...")
        counterparties = self.get_counterparties(address, data)
        print("[+] Building balance sheet...")
        balance_sheet  = self.get_balance_sheet(address, data, counterparties,  # NEW: Feature3
                                                identity, oracle=oracle)  # NEW: Feature3
        print("[+] Evaluating risk heuristics...")
        flags          = self.get_risk_flags(address, data, identity, counterparties)
        print("[+] Building transaction graph...")
        G              = self.grapher.build(data["normal"], enricher=self.enricher)
        metrics        = self.grapher.get_metrics(G)
        print("[+] Scanning for cross-chain bridge deposits...")
        bridge_events  = self.bridge_detector.detect(data["normal"], address)
        print("[+] Profiling transaction timing...")
        time_of_day    = self.detector.time_of_day_profile(data["normal"])

        ts = pd.DataFrame()
        if not data["normal"].empty:
            df_ts = data["normal"].set_index("timeStamp")
            ts    = pd.DataFrame({
                "tx_count":       df_ts.resample("ME").size(),
                "volume_eth_in":  df_ts[df_ts["direction"] == "in"].resample("ME")["value_eth"].sum(),
                "volume_eth_out": df_ts[df_ts["direction"] == "out"].resample("ME")["value_eth"].sum(),
            }).fillna(0)

        # NEW: Feature6 — export graph to GEXF + GraphML
        short         = f"{address[:8]}...{address[-4:]}"  # NEW: Feature6
        out_dir       = os.path.join(_SCRIPT_DIR, short)  # NEW: Feature6
        graph_exports = self.grapher.export_graph(  # NEW: Feature6
            G, out_dir, f"graph_{short}", formats=["gexf", "graphml"]  # NEW: Feature6
        )  # NEW: Feature6

        # NEW: BalanceSheetFetchCompleteness
        provider_states = {
            name: state.to_dict()
            for name, state in data["provider_states"].items()
        }
        result_warnings = []
        result_errors = []
        for name, state in provider_states.items():
            if state["status"] not in {"available", "empty"}:
                result_errors.append({
                    "code": "TRANSACTION_HISTORY_UNAVAILABLE",
                    "component": name,
                    "message": (
                        state.get("error", {}).get("message")
                        or f"{name} could not be retrieved."
                    ),
                    "severity": "error",
                    "provider": state.get("provider"),
                    "retryable": state["status"] in {"rate_limited", "failed"},
                })
            elif state.get("completeness") != "complete":
                result_warnings.append({
                    "code": "TRANSACTION_HISTORY_PARTIAL",
                    "component": name,
                    "message": "; ".join(state.get("warnings", []))
                    or f"{name} history is partial.",
                    "severity": "warning",
                    "provider": state.get("provider"),
                })
        if identity.get("balance_status") == "unavailable":
            result_errors.append({
                "code": "RPC_BALANCE_UNAVAILABLE",
                "component": "native_balance",
                "message": identity.get("balance_error")
                or "RPC balance read failed; balance is unavailable.",
                "severity": "error",
                "provider": "rpc",
                "retryable": True,
            })
        elif identity.get("balance_warning"):
            result_warnings.append({
                "code": "RPC_BALANCE_SNAPSHOT_UNPINNED",
                "component": "native_balance",
                "message": identity["balance_warning"],
                "severity": "warning",
                "provider": "rpc",
            })
        if identity.get("opening_balance_status") == "unavailable":
            result_warnings.append({
                "code": "RPC_OPENING_BALANCE_UNAVAILABLE",
                "component": "opening_balance",
                "message": identity.get("opening_balance_error")
                or "Historical opening balance is unavailable; reconciliation "
                "remains partial.",
                "severity": "warning",
                "provider": "rpc",
            })

        report = {
            "address":        address.lower(),
            "chain":          self.chain,
            "identity":       identity,
            "volume":         volume,
            "balance_sheet":  balance_sheet,
            "counterparties": counterparties,
            "risk_flags":     flags,
            "graph":          G,
            "graph_metrics":  metrics,
            "time_series":    ts,
            "time_of_day":    time_of_day,
            "bridge_events":  bridge_events,
            "raw_data":       data,
            "provider_states": provider_states,
            "result_status": "partial",
            "warnings": result_warnings,
            "errors": result_errors,
            "history_scope": {
                "start_block": data.get("history_start_block"),
                "end_block": data.get("history_end_block"),
                "opening_balance_block": identity.get(
                    "opening_balance_snapshot_block"
                ),
                "source": (
                    "Etherscan account/txlist + account/txlistinternal"
                ),
                "retrieved_at": data.get("history_retrieved_at"),
            },
            "graph_exports":  graph_exports,  # NEW: Feature6
        }

        # NEW: Feature7 — optional PDF export
        if export_pdf:  # NEW: Feature7
            if _REPORTLAB_AVAILABLE:  # NEW: Feature7
                try:  # NEW: Feature7
                    pdf_path          = ReportExporter(out_dir).export_investigation(report, self.chain_cfg)  # NEW: Feature7
                    report["pdf_report"] = pdf_path  # NEW: Feature7
                except Exception as e:  # NEW: Feature7
                    print(f"  [!!] PDF export failed: {e}")  # NEW: Feature7
                    report["pdf_report"] = None  # NEW: Feature7
            else:  # NEW: Feature7
                print("  [!!] PDF export skipped — reportlab not installed. "  # NEW: Feature7
                      "Run: pip install reportlab")  # NEW: Feature7
                report["pdf_report"] = None  # NEW: Feature7

        # NEW: Checkpoint cleanup — delete checkpoints now that fetch is complete
        self._cleanup_checkpoints()  # NEW: Checkpoint cleanup

        return report

    # ── WATCHLIST HELPER — Feature 8 ────────────────────────────  # NEW: Feature8

    def get_watchlist(self, report: dict) -> list:  # NEW: Feature8
        """  # NEW: Feature8
        Extract all unique addresses from an investigate() report  # NEW: Feature8
        as a watchlist for MempoolWatcher.  # NEW: Feature8
        """  # NEW: Feature8
        addrs = {report["address"].lower()}  # NEW: Feature8
        cps   = report.get("counterparties", pd.DataFrame())  # NEW: Feature8
        if not cps.empty and "address" in cps.columns:  # NEW: Feature8
            addrs.update(cps["address"].str.lower().tolist())  # NEW: Feature8
        return list(addrs)  # NEW: Feature8

    # ── REPORT PRINTER ───────────────────────────────────────────

    def print_report(self, report: dict):
        addr  = report["address"]
        ident = report["identity"]
        vol   = report["volume"]
        flags = report["risk_flags"]
        cps   = report["counterparties"]
        ts    = report["time_series"]
        token = self.chain_cfg["native_token"]

        def sep(title=""):
            print("\n" + "─" * 60)
            if title:
                print(f"  {title}")
                print("─" * 60)

        print(f"\n{'═'*60}")
        print(f"  INTELLIGENCE REPORT")
        print(f"  Target  : {addr}")
        print(f"  Chain   : {self.chain.upper()} ({self.chain_cfg['explorer_name']})")
        print(f"  Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
        print(f"{'═'*60}")

        sep("IDENTITY")
        # NEW: BalanceSheetFetchCompleteness
        balance_eth = ident.get("balance_eth")
        balance_display = (
            f"{_format_eth_amount(balance_eth, ident.get('balance_wei'))} {token}"
            if balance_eth is not None else "Unavailable (RPC)"
        )
        print(f"  Balance      : {balance_display}")
        print(f"  Nonce        : {ident['nonce']:,}")
        print(f"  Is Contract  : {ident['is_contract']}")
        print(f"  Known Label  : {ident['label'] or 'Unknown'}")
        print(f"  ENS Name     : {ident['ens'] or 'None'}")
        print(f"  Category     : {ident['category'] or 'Unknown'}")

        sep("ACTIVITY WINDOW")
        print(f"  First seen   : {vol['first_seen']}")
        print(f"  Last seen    : {vol['last_seen']}")
        print(f"  Active days  : {vol['active_days']:,}")

        sep("VOLUME")
        # NEW: Feature3 — display USD in parentheses if available
        _usd_in  = f"  (~${vol['eth_in_usd']:,.0f} USD)"  if vol.get("eth_in_usd")  is not None else ""  # NEW: Feature3
        _usd_out = f"  (~${vol['eth_out_usd']:,.0f} USD)" if vol.get("eth_out_usd") is not None else ""  # NEW: Feature3
        def _volume_eth(key):
            amount = vol.get(key)
            if amount is None:
                return "Unavailable"
            wei_key = (
                "total_tx_fees_wei"
                if key == "total_tx_fees_eth"
                else f"{key}_wei"
            )
            return _format_eth_amount(amount, vol.get(wei_key))

        print(f"  {token} In           : {_volume_eth('eth_in')}{_usd_in}")
        print(f"  {token} Out          : {_volume_eth('eth_out')}{_usd_out}")
        print(f"  Internal {token} In  : {_volume_eth('internal_eth_in')}")
        print(f"  Internal {token} Out : {_volume_eth('internal_eth_out')}")
        print(f"  Total Fees Paid  : {_volume_eth('total_tx_fees_eth')} {token}")
        print(f"  Unique Tokens    : {vol['unique_tokens']}")
        print(f"  USD valuation status: {vol.get('usd_valuation_status', 'not_requested')}")
        if vol.get("usd_valuation_basis"):
            print(f"  USD valuation basis: {vol['usd_valuation_basis']}")
        if vol.get("usd_valuation_time_range"):
            time_range = vol["usd_valuation_time_range"]
            print(
                "  USD valuation times: "
                f"{time_range['first_transaction']}–"
                f"{time_range['last_transaction']}"
            )

        sep("BALANCE SHEET")
        bs = report.get("balance_sheet", {})
        if bs:
            token_str = token
            def _usd(key):  # NEW: Feature3
                v = bs.get(f"{key}_usd")  # NEW: Feature3
                return f"  (~${v:,.0f} USD)" if v is not None else ""  # NEW: Feature3
            def _display_eth(key, precision=5):
                value = bs.get(key)
                if value is None or pd.isna(value):
                    return "Unavailable"
                wei_key = f"{key}_wei"
                if key == "unaccounted":
                    wei_key = "reconciliation_residual_wei"
                return (
                    f"{_format_eth_amount(value, bs.get(wei_key))} "
                    f"{token_str}{_usd(key)}"
                )

            # NEW: BalanceSheetFetchCompleteness
            coverage = bs.get("coverage", {})
            history_start = coverage.get("start_block")
            history_end = coverage.get("end_block")
            history_range = (
                f"{history_start if history_start is not None else 'unknown'}"
                f"–{history_end if history_end is not None else 'unknown'}"
            )
            print(f"  Status                : {bs.get('status', 'partial')}")
            print(
                "  Reconciliation Status: "
                f"{bs.get('reconciliation_status', 'partial')}"
            )
            print(
                "  Opening Balance Status: "
                f"{bs.get('opening_balance_status', 'unavailable')}"
            )
            print(f"  History Range         : {history_range}")
            provenance = bs.get("provenance", {})
            print(f"  Source                : {provenance.get('source', 'unknown')}")
            print(f"  Total Received       : {_display_eth('total_received')}")
            print(f"  Opening Balance      : {_display_eth('opening_balance_eth')}")
            print(f"  ── To Known CEX      : {_display_eth('to_known_cex')}")
            print(f"  ── To Known DeFi     : {_display_eth('to_known_defi')}")
            print(f"  ── To Known Bridge   : {_display_eth('to_known_bridge')}")
            mixer_value = bs.get("to_known_mixer")
            mixer_marker = (
                "  ⚠️" if mixer_value is not None and mixer_value > 0 else ""
            )
            print(
                f"  ── To Known Mixer    : "
                f"{_display_eth('to_known_mixer')}{mixer_marker}"
            )
            print(
                f"  ── To Known High-Risk: "
                f"{_display_eth('to_known_high_risk')}"
            )
            print(f"  ── To Unknown Addrs  : {_display_eth('to_unknown')}")
            print(f"  Total Outflows       : {_display_eth('total_outflows')}")
            print(f"  ── Fees Paid         : {_display_eth('fees_paid', 6)}")
            print(f"  ── Current Balance   : {_display_eth('current_balance')}")
            print(
                "  Reconciliation Residual: "
                f"{_display_eth('unaccounted')}"
            )
            known_share = bs.get(
                "known_destination_share_pct", bs.get("accounted_pct")
            )
            print(
                "  Known Destination Share: "
                f"{known_share:.1f}%"
                if known_share is not None and not pd.isna(known_share)
                else "  Known Destination Share: Unavailable"
            )
            labeled_recipients = bs.get("labeled_recipient_addresses")
            total_recipients = bs.get("recipient_addresses_total")
            print(
                "  Labeled Recipient Addresses: "
                f"{labeled_recipients} / {total_recipients} "
                f"({bs.get('recipient_label_coverage_pct'):.1f}%)"
                if labeled_recipients is not None
                and total_recipients is not None
                and bs.get("recipient_label_coverage_pct") is not None
                else (
                    "  Labeled Recipient Addresses: "
                    f"{labeled_recipients} / {total_recipients}"
                    if labeled_recipients is not None
                    and total_recipients is not None
                    else "  Labeled Recipient Addresses: Unavailable"
                )
            )
            if bs.get("recipient_label_coverage_basis"):
                print(
                    f"  Recipient label coverage basis: "
                    f"{bs['recipient_label_coverage_basis']}"
                )
            if bs.get("usd_valuation_basis"):
                print(
                    f"  USD valuation status: "
                    f"{bs.get('usd_valuation_status', 'unavailable')}"
                )
                print(f"  USD valuation basis: {bs['usd_valuation_basis']}")
            if bs.get("usd_valuation_timestamp"):
                print(f"  USD valuation time : {bs['usd_valuation_timestamp']}")
            if bs.get("residual_scope_note"):
                print(f"  Residual scope       : {bs['residual_scope_note']}")
            if bs.get("asset_scope_note"):
                print(f"  Asset scope          : {bs['asset_scope_note']}")

        sep("COUNTERPARTIES")
        if not cps.empty:
            print(f"  Total unique counterparties: {len(cps):,}")
            print(f"  Bidirectional relationships: {cps['is_bidirectional'].sum()}")

            print(f"\n  Top 5 Funders ({token} received from):")
            funders = _rank_counterparties(cps, "eth_received")
            for _, r in funders.iterrows():
                label = r.get("address_label") or r["address"]
                print(
                    f"    {label[:42]:42s}  "
                    f"{_format_eth_amount(r['eth_received'], r['eth_received_wei'])} "
                    f"{token}  ({r['recv_count']} txs)"
                )

            print(f"\n  Top 5 Recipients ({token} sent to):")
            recipients = _rank_counterparties(cps, "eth_sent")
            for _, r in recipients.iterrows():
                label = r.get("address_label") or r["address"]
                print(
                    f"    {label[:42]:42s}  "
                    f"{_format_eth_amount(r['eth_sent'], r['eth_sent_wei'])} "
                    f"{token}  ({r['sent_count']} txs)"
                )

        sep("CROSS-CHAIN BRIDGE ACTIVITY")
        self.bridge_detector.print_report(
            report.get("bridge_events", pd.DataFrame()), token=token
        )

        sep("RISK FLAGS")
        if flags:
            severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}  # NEW: Feature2
            flags_sorted   = sorted(flags, key=lambda x: severity_order.get(x["severity"], 4))
            for f in flags_sorted:
                icon = "🚨" if f["severity"] == "critical" else ("🔴" if f["severity"] == "high" else "🟡")  # NEW: Feature2
                print(f"  {icon} [{f['severity'].upper():8s}] {f['rule']}")
                print(f"         {f['evidence']}")
        else:
            print("  ✅ No risk flags triggered.")

        # ── SANCTIONS SCREENING ──────────────────────────────────────  # NEW: Feature2
        sep("SANCTIONS SCREENING")  # NEW: Feature2
        try:  # NEW: Feature2
            sc = SanctionsChecker()  # NEW: Feature2
            addr      = report.get("address", "")  # NEW: Feature2
            sc_result = sc.is_sanctioned(addr)  # NEW: Feature2
            hits = []  # NEW: Feature2
            if sc_result.get("hit"):  # NEW: Feature2
                hits.append({"address": addr, "entity": sc_result["entity"], "program": sc_result["program"]})  # NEW: Feature2
            cps = report.get("counterparties", pd.DataFrame())  # NEW: Feature2
            if isinstance(cps, pd.DataFrame) and not cps.empty and "address" in cps.columns:  # NEW: Feature2
                for cp_addr in cps["address"].dropna().unique():  # NEW: Feature2
                    r = sc.is_sanctioned(str(cp_addr))  # NEW: Feature2
                    if r.get("hit"):  # NEW: Feature2
                        hits.append({"address": cp_addr, "entity": r["entity"], "program": r["program"]})  # NEW: Feature2
            if hits:  # NEW: Feature2
                print(f"  ⛔ {len(hits)} OFAC SDN match(es) found:")  # NEW: Feature2
                for h in hits:  # NEW: Feature2
                    print(f"    Address : {h['address']}")  # NEW: Feature2
                    print(f"    Entity  : {h['entity']}")  # NEW: Feature2
                    print(f"    Program : {h['program']}")  # NEW: Feature2
                    print()  # NEW: Feature2
            else:  # NEW: Feature2
                print("  ✅ No OFAC SDN hits detected.")  # NEW: Feature2
        except Exception as e:  # NEW: Feature2
            print(f"  [!!] Sanctions screening unavailable: {e}")  # NEW: Feature2

        sep("ACTIVITY TIMELINE")
        if not ts.empty:
            for period, row in ts.iterrows():
                bar   = "█" * min(int(row["tx_count"]), 40)
                label = period.strftime("%Y-%m")
                print(f"  {label}  {bar}  ({int(row['tx_count'])})")

        sep("TIMING PROFILE (UTC)")
        tod = report.get("time_of_day", {})
        if tod:
            peak    = tod.get("peak_hour_utc", 0)
            tz_off  = tod.get("likely_tz_offset", 0)
            conc    = tod.get("concentration", 0)
            active  = tod.get("active_hours", [])
            dormant = tod.get("dormant_hours", [])
            tz_str  = f"UTC{'+' if tz_off >= 0 else ''}{tz_off}"

            print(f"  Peak hour (UTC)  : {peak:02d}:00")
            print(f"  Likely timezone  : {tz_str}  (rough estimate)")
            print(f"  Concentration    : {conc:.3f}  {'← possible automation' if conc > 0.4 else ''}")
            print(f"  Active hours UTC : {active}")
            print(f"  Silent hours UTC : {dormant[:8]}{'...' if len(dormant) > 8 else ''}")

            # ASCII hour heatmap
            hourly = tod.get("hourly_counts", {})
            if hourly:
                max_count = max(hourly.values()) or 1
                print(f"\n  Hourly activity heatmap (UTC 00–23):")
                bar_line  = "  "
                for h in range(24):
                    cnt   = hourly.get(h, 0)
                    level = int((cnt / max_count) * 8)
                    chars = ["·", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█"]
                    bar_line += chars[level]
                print(bar_line)
                print(f"  00             12             23")

        sep("GRAPH SUMMARY")
        G = report["graph"]
        print(f"  Nodes : {G.number_of_nodes()}")
        print(f"  Edges : {G.number_of_edges()}")

        gm = report["graph_metrics"]
        if not gm.empty and "betweenness" in gm.columns:
            print("\n  Top nodes by betweenness centrality:")
            for node, row in gm.head(5).iterrows():
                lbl = row.get("label") or node
                print(f"    {str(lbl)[:42]:42s}  betweenness={row['betweenness']:.4f}")

        # ── GRAPH EXPORTS ────────────────────────────────────────────  # NEW: Feature6
        graph_exports = report.get("graph_exports", [])  # NEW: Feature6
        if graph_exports:  # NEW: Feature6
            sep("GRAPH EXPORTS")  # NEW: Feature6
            for p in graph_exports:  # NEW: Feature6
                print(f"  {p}")  # NEW: Feature6

        # ── PDF REPORT ───────────────────────────────────────────────  # NEW: Feature7
        pdf_report = report.get("pdf_report")  # NEW: Feature7
        if pdf_report:  # NEW: Feature7
            sep("PDF REPORT")  # NEW: Feature7
            print(f"  {pdf_report}")  # NEW: Feature7

        print(f"\n{'═'*60}\n")


# ─────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────

def _parse_cli_enrich_usd(argv: list) -> bool:  # NEW: Feature3(USD trace)
    """Whether --enrich-usd was passed on the CLI. Extracted from __main__
    so the flag-parsing rule is unit-testable without running the script."""
    return "--enrich-usd" in argv


# ── NEW: StructuredReport ────────────────────────────────────────────────
# investigation_summary.json — a JSON-safe summary of an investigate() report,
# written to the output dir alongside the CSVs. This is the data source for
# the dashboard's ScoreCard (dashboard reads the file; it never imports this
# module). Pure/testable: build_investigation_summary() takes an
# already-computed report dict and does no I/O or network calls.

def _json_safe(value):  # NEW: StructuredReport
    """Recursively convert pandas/numpy values to JSON-serializable natives.
    NaN/NaT become None so json.dumps never raises on them."""
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        f = float(value)
        return None if f != f else f  # NaN != NaN
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, float):
        return None if value != value else value  # NaN != NaN
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return value


def _rank_counterparties(
    cps: pd.DataFrame,
    amount_col: str,
    n: int = 5,
) -> pd.DataFrame:
    if (
        not isinstance(cps, pd.DataFrame)
        or cps.empty
        or amount_col not in cps.columns
    ):
        return pd.DataFrame()
    rows = cps[cps[amount_col].notna() & (cps[amount_col] > 0)]
    sort_columns = [amount_col]
    ascending = [False]
    if "address" in rows.columns:
        sort_columns.append("address")
        ascending.append(True)
    return rows.sort_values(
        sort_columns,
        ascending=ascending,
        kind="mergesort",
    ).head(n)


def _top_counterparties(cps, amount_col: str, count_col: str, n: int = 5) -> list[dict]:  # NEW: StructuredReport
    """Top-N counterparties by `amount_col`, mirroring print_report()'s
    'Top 5 Funders/Recipients' tables."""
    rows = _rank_counterparties(cps, amount_col, n)
    if rows.empty:
        return []
    out = []
    for _, r in rows.iterrows():
        wei_value = r.get(f"{amount_col}_wei")
        if wei_value is None or pd.isna(wei_value):
            wei_value = _eth_to_wei(r.get(amount_col))
        out.append({
            "address": r.get("address"),
            "label":   r.get("address_label") or r.get("address"),
            "eth":     float(r.get(amount_col, 0.0)),
            "wei":     str(wei_value) if wei_value is not None else None,
            "txs":     int(r.get(count_col, 0)) if pd.notna(r.get(count_col)) else 0,
        })
    return out


def build_investigation_summary(report: dict, chain_cfg: dict,  # NEW: StructuredReport
                                sanctioned: "bool | None" = None) -> dict:
    """
    Pure, JSON-safe summary of an investigate() report — everything the
    dashboard ScoreCard needs, keyed by meaning rather than scraped from a
    print() format. No side effects, no network calls.
    """
    ident = report.get("identity", {}) or {}
    vol   = report.get("volume", {}) or {}
    bs    = report.get("balance_sheet", {}) or {}
    flags = report.get("risk_flags", []) or []
    cps   = report.get("counterparties", pd.DataFrame())
    G     = report.get("graph")
    balance_sheet = dict(bs)
    if "status" not in balance_sheet:
        balance_sheet.update(BalanceSheetMetadata(
            status="partial",
            reconciliation_status="partial",
            coverage=report.get("history_scope", {}),
            completeness=report.get("provider_states", {}),
            provenance={
                "source": "legacy result; provider provenance unavailable",
                "retrieved_at": None,
            },
            residual_scope_note=(
                "Residual may include ETH absent from txlist and txlistinternal, "
                "including validator withdrawals, block rewards, and "
                "self-destruct payouts; those endpoints are not queried here."
            ),
            asset_scope_note=(
                "WETH wrap/unwrap is shown only as native ETH sent to or received "
                "from the WETH contract; no token ledger is included."
            ),
        ).to_dict())
    provider_states = {
        name: state.to_dict() if hasattr(state, "to_dict") else state
        for name, state in report.get("provider_states", {}).items()
    }
    identity_balance = ident.get("balance_eth")

    summary = {
        "schema_version": 1,
        "result_type": "wallet_investigation",
        "result_id": f"investigation:{report.get('chain', 'ethereum')}:{str(report.get('address', '')).lower()}",
        "status": report.get(
            "result_status",
            "completed"
            if balance_sheet.get("reconciliation_status") == "reconciled"
            else "partial",
        ),
        "request": {
            "chain": report.get("chain"),
            "address": report.get("address"),
            "enrich_usd": report.get("enrich_usd"),
            "web_enrichment": "not_requested",
        },
        "address":        report.get("address"),
        "chain":          report.get("chain"),
        "native_token":   chain_cfg.get("native_token", "ETH"),
        "generated_at":   datetime.now(timezone.utc).isoformat(),
        "identity": {
            "balance_eth": identity_balance,
            "balance_wei": ident.get("balance_wei"),
            "balance_status": ident.get(
                "balance_status",
                "available" if identity_balance is not None else "unavailable",
            ),
            "balance_snapshot_block": ident.get("balance_snapshot_block"),
            "balance_source": ident.get("balance_source"),
            "balance_retrieved_at": ident.get("balance_retrieved_at"),
            "balance_warning": ident.get("balance_warning"),
            "balance_error": ident.get("balance_error"),
            "opening_balance_eth": ident.get("opening_balance_eth"),
            "opening_balance_wei": ident.get("opening_balance_wei"),
            "opening_balance_status": ident.get(
                "opening_balance_status", "unavailable"
            ),
            "opening_balance_snapshot_block": ident.get(
                "opening_balance_snapshot_block"
            ),
            "opening_balance_source": ident.get("opening_balance_source"),
            "opening_balance_retrieved_at": ident.get(
                "opening_balance_retrieved_at"
            ),
            "opening_balance_error": ident.get("opening_balance_error"),
            "nonce":       ident.get("nonce"),
            "is_contract": ident.get("is_contract"),
            "label":       ident.get("label"),
            "ens":         ident.get("ens"),
            "category":    ident.get("category"),
            "is_cex":      ident.get("is_cex"),
            "is_mixer":    ident.get("is_mixer"),
        },
        "activity": {
            "first_seen":  vol.get("first_seen"),
            "last_seen":   vol.get("last_seen"),
            "active_days": vol.get("active_days"),
        },
        "volume": {
            "eth_in":            vol.get("eth_in"),
            "eth_in_wei":        vol.get("eth_in_wei"),
            "eth_out":           vol.get("eth_out"),
            "eth_out_wei":       vol.get("eth_out_wei"),
            "internal_eth_in":   vol.get("internal_eth_in"),
            "internal_eth_in_wei": vol.get("internal_eth_in_wei"),
            "internal_eth_out":  vol.get("internal_eth_out"),
            "internal_eth_out_wei": vol.get("internal_eth_out_wei"),
            "total_tx_fees_eth": vol.get("total_tx_fees_eth"),
            "total_tx_fees_wei": vol.get("total_tx_fees_wei"),
            "unique_tokens":     vol.get("unique_tokens"),
            "eth_in_usd":        vol.get("eth_in_usd"),
            "eth_out_usd":       vol.get("eth_out_usd"),
            "status":            vol.get("status"),
            "usd_valuation_basis": vol.get("usd_valuation_basis"),
            "usd_valuation_status": vol.get("usd_valuation_status"),
            "usd_valuation_time_range": vol.get("usd_valuation_time_range"),
        },
        "balance_sheet": balance_sheet,
        "provider_states": provider_states,
        "history_scope": report.get("history_scope"),
        "counterparties": {
            "total_unique":  int(len(cps)) if isinstance(cps, pd.DataFrame) else 0,
            "bidirectional": (
                int(cps["is_bidirectional"].sum())
                if isinstance(cps, pd.DataFrame) and not cps.empty and "is_bidirectional" in cps.columns
                else 0
            ),
            "funders":    _top_counterparties(cps, "eth_received", "recv_count"),
            "recipients": _top_counterparties(cps, "eth_sent", "sent_count"),
        },
        "risk_flags": [
            {"rule": f.get("rule"), "severity": f.get("severity"), "evidence": f.get("evidence")}
            for f in flags
        ],
        "sanctioned": sanctioned,
        "graph": {
            "nodes": G.number_of_nodes() if G is not None else 0,
            "edges": G.number_of_edges() if G is not None else 0,
        },
        "web_intelligence": {
            "status": "not_requested",
            "mentions": [],
            "claims": [],
            "contradictions": [],
            "summary": None,
        },
        "evidence": {
            "status": "partial",
            "evidence_ids": [],
        },
        "warnings": report.get("warnings", []),
        "errors": report.get("errors", []),
    }
    return _json_safe(summary)


def _compute_sanctioned_flag(report: dict) -> "bool | None":  # NEW: StructuredReport
    """Mirrors print_report()'s SANCTIONS SCREENING section: True if the
    target address or any counterparty is an OFAC SDN match, False if the
    screening ran clean, None if the sanctions list itself is unavailable."""
    try:
        sc   = SanctionsChecker()
        addr = report.get("address", "")
        if sc.is_sanctioned(addr).get("hit"):
            return True
        cps = report.get("counterparties", pd.DataFrame())
        if isinstance(cps, pd.DataFrame) and not cps.empty and "address" in cps.columns:
            for cp_addr in cps["address"].dropna().unique():
                if sc.is_sanctioned(str(cp_addr)).get("hit"):
                    return True
        return False
    except Exception:
        return None


def write_investigation_summary(report: dict, chain_cfg: dict, out_dir: str,  # NEW: StructuredReport
                                sanctioned: "bool | None" = None) -> "str | None":
    """Serialize build_investigation_summary() to
    <out_dir>/investigation_summary.json. Fail-safe: any error is logged as
    a warning and returns None — the investigation itself has already
    completed by the time this runs, so a serialization failure never blocks
    the CLI or the CSV exports."""
    try:
        summary = build_investigation_summary(report, chain_cfg, sanctioned=sanctioned)
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, "investigation_summary.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

        # NEW: EvidencePersistence — record a system-derived evidence artifact for
        # the investigation result when the persistent evidence schema is ready.
        try:
            from core.evidence import persist_result_evidence
            address = str(report.get("address") or "").lower()
            chain = str(report.get("chain") or "ethereum").lower()
            persist_result_evidence(
                result_type="wallet_investigation",
                result_id=f"investigation:{chain}:{address}",
                chain=chain,
                address=address if address else None,
                payload={
                    "artifact": "investigation_summary.json",
                    "path": path,
                    "status": summary.get("status"),
                    "source": "system",
                },
                source="system",
                evidence_type="report_snapshot",
                status="derived",
            )
        except Exception as exc:
            print(f"  [!!] Investigation evidence persistence unavailable: {exc}")

        return path
    except Exception as e:
        print(f"  [!!] Structured summary write failed: {e} — ScoreCard will fall back to terminal parsing")
        return None


if __name__ == "__main__":
    TARGET = sys.argv[1] if len(sys.argv) > 1 else "0xc7A253fD3C61CF69d043e6184c107dF4E29475B5"
    CHAIN  = sys.argv[2] if len(sys.argv) > 2 else "ethereum"
    ENRICH_USD = _parse_cli_enrich_usd(sys.argv)  # NEW: Feature3(USD trace)

    inv    = WalletInvestigator(chain=CHAIN)
    report = inv.investigate(TARGET, enrich_usd=ENRICH_USD, export_pdf=True)  # NEW: Feature3(USD trace) Feature7
    inv.print_report(report)

    short   = f"{TARGET[:8]}...{TARGET[-4:]}"
    out_dir = os.path.join(_SCRIPT_DIR, short)
    os.makedirs(out_dir, exist_ok=True)

    for name, df in report["raw_data"].items():
        if isinstance(df, pd.DataFrame) and not df.empty:
            path = os.path.join(out_dir, f"output_{short}_{name}.csv")
            df.to_csv(path, index=False)
            print(f"[+] Saved: {path}")

    # Save bridge events if any detected
    bridge_df = report.get("bridge_events", pd.DataFrame())
    if not bridge_df.empty:
        bridge_path = os.path.join(out_dir, f"bridge_events_{short}.csv")
        bridge_df.to_csv(bridge_path, index=False)
        print(f"[+] Bridge events saved: {bridge_path}")

    # NEW: StructuredReport — JSON summary for the dashboard's ScoreCard,
    # replacing terminal-output regex scraping. Fail-safe: a serialization
    # error only logs a warning (inside write_investigation_summary) and
    # never blocks the CLI, which has already completed by this point.
    sanctioned    = _compute_sanctioned_flag(report)  # NEW: StructuredReport
    summary_path  = write_investigation_summary(report, inv.chain_cfg, out_dir, sanctioned=sanctioned)  # NEW: StructuredReport
    if summary_path:  # NEW: StructuredReport
        print(f"[+] Saved: {summary_path}")  # NEW: StructuredReport