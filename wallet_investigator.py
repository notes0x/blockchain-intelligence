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

import os
import sys
import json
import time
import requests
import pandas as pd
import numpy as np
import networkx as nx

from datetime import datetime, timezone
from dotenv import load_dotenv
from web3 import Web3

load_dotenv()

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

# ─────────────────────────────────────────────────────────────────
# KNOWN LABELS DATABASE
# ─────────────────────────────────────────────────────────────────

KNOWN_LABELS = {
    # ── Centralized Exchanges ─────────────────────────────────────
    "0x28c6c06298d514db089934071355e5743bf21d60": {"label": "Binance Hot Wallet 14",         "category": "cex"},
    "0x21a31ee1afc51d94c2efccaa2092ad1028285549": {"label": "Binance Hot Wallet 20",         "category": "cex"},
    "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": {"label": "Binance Hot Wallet 6",          "category": "cex"},
    "0x0d0707963952f2fba59dd06f2b425ace40b492fe": {"label": "Gate.io Hot Wallet",            "category": "cex"},
    "0x6cc5f688a315f3dc28a7781717a9a798a59fda7b": {"label": "OKX Hot Wallet",                "category": "cex"},
    "0x2910543af39aba0cd09dbb2d50200b3e800a63d2": {"label": "Kraken Hot Wallet",             "category": "cex"},
    "0xa9d1e08c7793af67e9d92fe308d5697fb81d3e43": {"label": "Coinbase Hot Wallet",           "category": "cex"},
    "0x77696bb39917c91a0c3d2f8c0b58da38d580fc3d": {"label": "Coinbase 2",                    "category": "cex"},
    "0xf89d7b9c864f589bbf53a82105107622b35eaa40": {"label": "Bybit Hot Wallet",              "category": "cex"},
    "0x56eddb7aa87536c09ccc2793473599fd21a8b17f": {"label": "Binance Hot Wallet 17",         "category": "cex"},
    "0x9696f59e4d72e237be84ffd425dcad154bf96976": {"label": "Binance Hot Wallet 18",         "category": "cex"},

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

    # ── John Daghita (Lick) Investigation ────────────────────────────
    "0xc7a253fd3c61cf69d043e6184c107df4e29475b5": {"label": "USG Bitfinex Seizure Address",        "category": "high_risk"},
    "0x8924b17fd7512953949de703a7c97484e66e0bec": {"label": "John Daghita Wallet 1",               "category": "high_risk"},
    "0x8924c9f36cb96956649a947aa7ec5e036bd40bec": {"label": "John Daghita Wallet 2",               "category": "high_risk"},
    "0xc9e6e51c7da9ff1198fdc5b3369efeda9b19c34c": {"label": "Layering Wallet — USG Feeder",        "category": "high_risk"},
    "0xe0f7a45a491d53f9361d35b4ef9908986d3b37b7": {"label": "MEXC Feeder — Fake_Phishing1738314",  "category": "high_risk"},

}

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
        outgoing = df[
            (df["direction"] == "out") &
            (df["isError"]   == 0)    &
            (df["value_eth"] > 0)     # token-only bridge calls have value=0 — skip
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

    def _wait(self):
        elapsed = time.time() - self._last_req
        if elapsed < self.rate_limit:
            time.sleep(self.rate_limit - elapsed)
        self._last_req = time.time()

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
                        raise Exception(f"API error: {data.get('message')} — {result}")

                return data

            except requests.exceptions.ReadTimeout:
                wait = 5 * (attempt + 1)
                print(f"  [!!] Read timeout on attempt {attempt+1}/{retries} — "
                      f"retrying in {wait}s...")
                time.sleep(wait)

            except requests.exceptions.RequestException as e:
                raise ConnectionError(f"Request failed: {e}")

        raise ConnectionError(f"Request failed after {retries} retries")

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

class DataNormalizer:
    """Converts raw API responses into clean analysis-ready DataFrames."""

    @staticmethod
    def normal_txs(raw: list[dict], source_address: str) -> pd.DataFrame:
        if not raw:
            return pd.DataFrame()

        df   = pd.DataFrame(raw)
        addr = source_address.lower()

        df["blockNumber"]   = df["blockNumber"].astype(int)
        df["timeStamp"]     = pd.to_datetime(df["timeStamp"].astype(int), unit="s", utc=True)
        df["value_eth"]     = df["value"].astype(float) / 1e18
        df["gasUsed"]       = df["gasUsed"].astype(int)
        df["gasPrice_gwei"] = df["gasPrice"].astype(float) / 1e9
        df["txFee_eth"]     = (df["gasUsed"] * df["gasPrice_gwei"]) / 1e9
        df["isError"]       = df["isError"].astype(int)
        df["from"]          = df["from"].str.lower()
        df["to"]            = df["to"].fillna("").str.lower()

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

        cols = ["hash", "blockNumber", "timeStamp", "from", "to", "value_eth",
                "direction", "gasUsed", "gasPrice_gwei", "txFee_eth",
                "isError", "is_contract_call", "function_selector", "function_name"]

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
        df["tokenDecimal"] = df["tokenDecimal"].astype(int)
        df["value_norm"]   = df.apply(
            lambda r: float(r["value"]) / (10 ** r["tokenDecimal"]), axis=1
        )
        df["direction"] = np.where(df["from"] == addr, "out", "in")

        cols = ["hash", "timeStamp", "from", "to", "value_norm",
                "tokenSymbol", "tokenName", "contractAddress", "direction"]
        existing = [c for c in cols if c in df.columns]
        return df[existing].drop_duplicates(subset="hash").reset_index(drop=True)

    @staticmethod
    def internal_txs(raw: list[dict], source_address: str) -> pd.DataFrame:
        if not raw:
            return pd.DataFrame()

        df   = pd.DataFrame(raw)
        addr = source_address.lower()

        df["timeStamp"] = pd.to_datetime(df["timeStamp"].astype(int), unit="s", utc=True)
        df["value_eth"] = df["value"].astype(float) / 1e18
        df["from"]      = df["from"].str.lower()
        df["to"]        = df["to"].fillna("").str.lower()
        df["direction"] = np.where(df["from"] == addr, "out", "in")

        cols = ["hash", "timeStamp", "from", "to", "value_eth", "direction"]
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

        edges = (
            df[df.get("isError", pd.Series(0)) != 1]
            .groupby(["from", "to"])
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
        self.enricher        = LabelEnricher(w3=self.w3)
        self.normalizer      = DataNormalizer()
        self.detector        = PatternDetector()
        self.grapher         = GraphBuilder()
        self.bridge_detector = BridgeDetector(source_chain=chain)

    # ── DATA COLLECTION ──────────────────────────────────────────

    def collect(self, address: str, start_block: int = 0) -> dict[str, pd.DataFrame]:
        addr = address.lower()
        print(f"\n[+] Collecting data for {addr[:12]}...")

        raw_normal   = self.etherscan.get_normal_transactions(addr, start_block)
        raw_internal = self.etherscan.get_internal_transactions(addr, start_block)
        raw_erc20    = self.etherscan.get_erc20_transfers(addr, start_block)

        normal   = self.normalizer.normal_txs(raw_normal, addr)
        internal = self.normalizer.internal_txs(raw_internal, addr)
        erc20    = self.normalizer.erc20_transfers(raw_erc20, addr)

        print(f"  [OK] Normal txs   : {len(normal):,}")
        print(f"  [OK] Internal txs : {len(internal):,}")
        print(f"  [OK] ERC-20 txs   : {len(erc20):,}")

        return {"normal": normal, "internal": internal, "erc20": erc20}

    # ── IDENTITY LAYER ───────────────────────────────────────────

    def get_identity(self, address: str) -> dict:
        checksummed = Web3.to_checksum_address(address)
        balance     = float(self.w3.from_wei(self.w3.eth.get_balance(checksummed), "ether"))
        nonce       = self.w3.eth.get_transaction_count(checksummed)
        code        = self.w3.eth.get_code(checksummed)
        is_contract = code != b'' and len(code) > 2
        label_info  = self.enricher.lookup(address)

        return {
            "address":     address.lower(),
            "balance_eth": balance,
            "nonce":       nonce,
            "is_contract": is_contract,
            "label":       label_info.get("label"),
            "ens":         label_info.get("ens"),
            "category":    label_info.get("category"),
            "is_cex":      label_info.get("is_cex"),
            "is_mixer":    label_info.get("is_mixer"),
        }

    # ── VOLUME LAYER ─────────────────────────────────────────────

    def get_volume(self, address: str, data: dict) -> dict:
        addr     = address.lower()
        normal   = data["normal"]
        internal = data["internal"]
        erc20    = data["erc20"]

        result = {
            "eth_in":             0.0,
            "eth_out":            0.0,
            "internal_eth_in":    0.0,
            "internal_eth_out":   0.0,
            "total_tx_fees_eth":  0.0,
            "unique_tokens":      0,
            "first_seen":         None,
            "last_seen":          None,
            "active_days":        0,
        }

        if not normal.empty:
            result["eth_in"]            = normal[normal["direction"] == "in"]["value_eth"].sum()
            result["eth_out"]           = normal[normal["direction"] == "out"]["value_eth"].sum()
            result["total_tx_fees_eth"] = normal[normal["from"] == addr]["txFee_eth"].sum()
            result["first_seen"]        = normal["timeStamp"].min()
            result["last_seen"]         = normal["timeStamp"].max()
            result["active_days"]       = (
                result["last_seen"] - result["first_seen"]
            ).days if result["first_seen"] else 0

        if not internal.empty:
            result["internal_eth_in"]  = internal[internal["direction"] == "in"]["value_eth"].sum()
            result["internal_eth_out"] = internal[internal["direction"] == "out"]["value_eth"].sum()

        if not erc20.empty:
            result["unique_tokens"] = erc20["tokenSymbol"].nunique()

        return result

    # ── BALANCE SHEET ────────────────────────────────────────────

    def get_balance_sheet(self, address: str, data: dict,
                          counterparties: pd.DataFrame,
                          identity: dict) -> dict:
        """
        ETH reconciliation balance sheet.

        Answers: of all ETH received, where did it go?

        Categories
        ----------
        total_received      : ETH in (normal + internal)
        to_known_cex        : ETH sent to labelled exchange addresses
        to_known_defi       : ETH sent to labelled DeFi contracts
        to_known_bridge     : ETH sent to labelled bridge contracts
        to_known_mixer      : ETH sent to labelled mixer addresses
        to_unknown          : ETH sent to addresses with no label
        fees_paid           : gas fees spent
        current_balance     : live on-chain balance
        unaccounted         : total_received - all outflows - fees - balance
                              (should be near zero; large value = data gap)
        accounted_pct       : % of inflows traced to a known destination
        """
        addr   = address.lower()
        normal = data["normal"]

        total_received = (
            normal[normal["direction"] == "in"]["value_eth"].sum()
            + data["internal"][data["internal"]["direction"] == "in"]["value_eth"].sum()
            if not data["internal"].empty else
            normal[normal["direction"] == "in"]["value_eth"].sum()
        )

        fees_paid       = normal[normal["from"] == addr]["txFee_eth"].sum() \
                          if not normal.empty else 0.0
        current_balance = identity.get("balance_eth", 0.0)

        # Categorise outflows using counterparty label data
        to_cex    = 0.0
        to_defi   = 0.0
        to_bridge = 0.0
        to_mixer  = 0.0
        to_unknown = 0.0

        if not counterparties.empty and not normal.empty:
            # Build address → category map from enriched counterparties
            cat_map = {}
            if "address_category" in counterparties.columns:
                cat_map = dict(zip(
                    counterparties["address"],
                    counterparties["address_category"].fillna("unknown")
                ))

            out_txs = normal[
                (normal["direction"] == "out") & (normal["isError"] == 0)
            ]

            for _, tx in out_txs.iterrows():
                cat = cat_map.get(tx["to"], "unknown")
                v   = tx["value_eth"]
                if cat == "cex":
                    to_cex    += v
                elif cat == "defi":
                    to_defi   += v
                elif cat == "bridge":
                    to_bridge += v
                elif cat == "mixer":
                    to_mixer  += v
                else:
                    to_unknown += v

        total_outflows = to_cex + to_defi + to_bridge + to_mixer + to_unknown
        unaccounted    = total_received - total_outflows - fees_paid - current_balance
        accounted_pct  = (
            ((to_cex + to_defi + to_bridge + to_mixer) / total_received * 100)
            if total_received > 0 else 0.0
        )

        return {
            "total_received":  total_received,
            "to_known_cex":    to_cex,
            "to_known_defi":   to_defi,
            "to_known_bridge": to_bridge,
            "to_known_mixer":  to_mixer,
            "to_unknown":      to_unknown,
            "fees_paid":       fees_paid,
            "current_balance": current_balance,
            "unaccounted":     unaccounted,
            "accounted_pct":   accounted_pct,
        }

    # ── COUNTERPARTY LAYER ───────────────────────────────────────

    def get_counterparties(self, address: str, data: dict) -> pd.DataFrame:
        """
        Build a counterparty table from normal and ERC-20 transactions.
        Fully vectorised — no iterrows, safe on large wallets.
        """
        addr   = address.lower()
        normal = data["normal"]

        if normal.empty:
            return pd.DataFrame()

        # ── Outgoing txs ─────────────────────────────────────────
        out_df = normal[
            (normal["from"] == addr) & (normal["to"] != addr) & (normal["to"] != "")
        ][["to", "value_eth", "timeStamp"]].copy()
        out_df.columns = ["address", "eth_sent", "ts"]
        out_df["eth_received"] = 0.0

        # ── Incoming txs ─────────────────────────────────────────
        in_df = normal[
            (normal["to"] == addr) & (normal["from"] != addr) & (normal["from"] != "")
        ][["from", "value_eth", "timeStamp"]].copy()
        in_df.columns = ["address", "eth_received", "ts"]
        in_df["eth_sent"] = 0.0

        combined = pd.concat([out_df, in_df], ignore_index=True)

        agg = combined.groupby("address").agg(
            eth_sent     = ("eth_sent",     "sum"),
            eth_received = ("eth_received", "sum"),
            sent_count   = ("eth_sent",     lambda x: (x > 0).sum()),
            recv_count   = ("eth_received", lambda x: (x > 0).sum()),
            first_seen   = ("ts",           "min"),
            last_seen    = ("ts",           "max"),
        ).reset_index()

        # ── ERC-20 token interaction counts ───────────────────────
        if not data["erc20"].empty:
            erc20 = data["erc20"]
            token_peers = pd.concat([
                erc20[erc20["from"] == addr]["to"],
                erc20[erc20["to"]   == addr]["from"],
            ]).value_counts().rename("token_interactions").reset_index()
            token_peers.columns = ["address", "token_interactions"]
            agg = agg.merge(token_peers, on="address", how="left")
            agg["token_interactions"] = agg["token_interactions"].fillna(0).astype(int)
        else:
            agg["token_interactions"] = 0

        agg["total_interactions"] = (
            agg["sent_count"] + agg["recv_count"] + agg["token_interactions"]
        )
        agg["net_flow_eth"]     = agg["eth_received"] - agg["eth_sent"]
        agg["is_bidirectional"] = (agg["sent_count"] > 0) & (agg["recv_count"] > 0)

        agg = self.enricher.enrich_df(agg, "address")
        return agg.sort_values("total_interactions", ascending=False).reset_index(drop=True)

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
                for a, info in KNOWN_LABELS.items()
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
                    label     = KNOWN_LABELS.get(addr_matched.lower(), {}).get("label", addr_matched)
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
            eth_in  = normal[normal["direction"] == "in"]["value_eth"].sum()
            eth_out = normal[normal["direction"] == "out"]["value_eth"].sum()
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

        return flags

    # ── MAIN INVESTIGATE METHOD ──────────────────────────────────

    def investigate(self, address: str, start_block: int = 0) -> dict:
        print(f"\n{'='*60}")
        print(f"  INVESTIGATING: {address}")
        print(f"  Chain: {self.chain.upper()} ({self.chain_cfg['native_token']})")
        print(f"{'='*60}")

        data           = self.collect(address, start_block)
        print("\n[+] Building identity profile...")
        identity       = self.get_identity(address)
        print("[+] Computing volume metrics...")
        volume         = self.get_volume(address, data)
        print("[+] Extracting counterparties...")
        counterparties = self.get_counterparties(address, data)
        print("[+] Building balance sheet...")
        balance_sheet  = self.get_balance_sheet(address, data, counterparties, identity)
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

        return {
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
        }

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
        print(f"  Balance      : {ident['balance_eth']:.8f} {token}")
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
        print(f"  {token} In           : {vol['eth_in']:.5f}")
        print(f"  {token} Out          : {vol['eth_out']:.5f}")
        print(f"  Internal {token} In  : {vol['internal_eth_in']:.5f}")
        print(f"  Internal {token} Out : {vol['internal_eth_out']:.5f}")
        print(f"  Total Fees Paid  : {vol['total_tx_fees_eth']:.6f} {token}")
        print(f"  Unique Tokens    : {vol['unique_tokens']}")

        sep("BALANCE SHEET")
        bs = report.get("balance_sheet", {})
        if bs:
            token_str = token
            print(f"  Total Received       : {bs['total_received']:.5f} {token_str}")
            print(f"  ── To Known CEX      : {bs['to_known_cex']:.5f} {token_str}")
            print(f"  ── To Known DeFi     : {bs['to_known_defi']:.5f} {token_str}")
            print(f"  ── To Known Bridge   : {bs['to_known_bridge']:.5f} {token_str}")
            print(f"  ── To Known Mixer    : {bs['to_known_mixer']:.5f} {token_str}",
                  "  ⚠️" if bs['to_known_mixer'] > 0 else "")
            print(f"  ── To Unknown Addrs  : {bs['to_unknown']:.5f} {token_str}")
            print(f"  ── Fees Paid         : {bs['fees_paid']:.6f} {token_str}")
            print(f"  ── Current Balance   : {bs['current_balance']:.5f} {token_str}")
            print(f"  Unaccounted          : {bs['unaccounted']:.5f} {token_str}",
                  "  ← data gap" if abs(bs['unaccounted']) > 0.01 else "")
            print(f"  Accounted For        : {bs['accounted_pct']:.1f}%")

        sep("COUNTERPARTIES")
        if not cps.empty:
            print(f"  Total unique counterparties: {len(cps):,}")
            print(f"  Bidirectional relationships: {cps['is_bidirectional'].sum()}")

            print(f"\n  Top 5 Funders ({token} received from):")
            funders = cps[cps["eth_received"] > 0].head(5)
            for _, r in funders.iterrows():
                label = r.get("address_label") or r["address"]
                print(f"    {label[:42]:42s}  {r['eth_received']:.5f} {token}  ({r['recv_count']} txs)")

            print(f"\n  Top 5 Recipients ({token} sent to):")
            recipients = cps[cps["eth_sent"] > 0].head(5)
            for _, r in recipients.iterrows():
                label = r.get("address_label") or r["address"]
                print(f"    {label[:42]:42s}  {r['eth_sent']:.5f} {token}  ({r['sent_count']} txs)")

        sep("CROSS-CHAIN BRIDGE ACTIVITY")
        self.bridge_detector.print_report(
            report.get("bridge_events", pd.DataFrame()), token=token
        )

        sep("RISK FLAGS")
        if flags:
            severity_order = {"high": 0, "medium": 1, "low": 2}
            flags_sorted   = sorted(flags, key=lambda x: severity_order.get(x["severity"], 3))
            for f in flags_sorted:
                icon = "🔴" if f["severity"] == "high" else "🟡"
                print(f"  {icon} [{f['severity'].upper():6s}] {f['rule']}")
                print(f"         {f['evidence']}")
        else:
            print("  ✅ No risk flags triggered.")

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

        print(f"\n{'═'*60}\n")


# ─────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    TARGET = sys.argv[1] if len(sys.argv) > 1 else "0xc7A253fD3C61CF69d043e6184c107dF4E29475B5"
    CHAIN  = sys.argv[2] if len(sys.argv) > 2 else "ethereum"

    inv    = WalletInvestigator(chain=CHAIN)
    report = inv.investigate(TARGET)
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