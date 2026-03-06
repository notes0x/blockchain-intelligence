"""
test_runner.py
==============
Single file that tests every module from the curriculum.
Run this with: python test_runner.py

All tests use live data pulled from the chain/Etherscan.
Each section is independent — comment out any section you want to skip.
"""

import os
import sys
import json
import time
import requests
import pandas as pd
from dotenv import load_dotenv
from web3 import Web3

load_dotenv()

# ─────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────

def get_w3() -> Web3:
    rpc_url = os.getenv("ALCHEMY_MAINNET_URL")
    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 30}))
    if not w3.is_connected():
        raise ConnectionError("Cannot connect to Ethereum node. Check your ALCHEMY_MAINNET_URL.")
    print(f"[+] Connected. Latest block: {w3.eth.block_number:,}")
    return w3

w3 = get_w3()

# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def section(title: str):
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)

def ok(msg): print(f"  [OK]  {msg}")
def info(msg): print(f"  [>>]  {msg}")
def warn(msg): print(f"  [!!]  {msg}")

# ─────────────────────────────────────────────
# SECTION 1: BLOCK + TRANSACTION QUERIES
# ─────────────────────────────────────────────

section("1. BLOCK + TRANSACTION QUERIES")

block = w3.eth.get_block("latest", full_transactions=True)
ok(f"Block number   : {block.number:,}")
ok(f"Transactions   : {len(block.transactions)}")
ok(f"Miner          : {block.miner}")
ok(f"Timestamp      : {pd.to_datetime(block.timestamp, unit='s', utc=True)}")

# Flatten block into DataFrame
rows = []
for tx in block.transactions:
    rows.append({
        "hash"         : tx.hash.hex(),
        "from"         : tx["from"],
        "to"           : tx.to if tx.to else "CONTRACT_DEPLOY",
        "value_eth"    : float(w3.from_wei(tx.value, "ether")),
        "gas"          : tx.gas,
        "gas_price_gwei": float(w3.from_wei(tx.gasPrice, "gwei")),
        "has_input"    : len(tx.input) > 2,
    })

df_block = pd.DataFrame(rows)

plain_eth      = df_block[~df_block["has_input"]]
contract_calls = df_block[df_block["has_input"]]
deployments    = df_block[df_block["to"] == "CONTRACT_DEPLOY"]

ok(f"Plain ETH transfers    : {len(plain_eth)}")
ok(f"Contract interactions  : {len(contract_calls)}")
ok(f"Contract deployments   : {len(deployments)}")
ok(f"Total ETH moved        : {df_block['value_eth'].sum():.4f} ETH")

if not df_block.empty:
    top_tx = df_block.loc[df_block["value_eth"].idxmax()]
    ok(f"Largest transfer       : {top_tx['value_eth']:.4f} ETH")
    info(f"  From : {top_tx['from']}")
    info(f"  To   : {top_tx['to']}")

# ─────────────────────────────────────────────
# SECTION 2: WALLET BALANCE + NONCE
# ─────────────────────────────────────────────

section("2. WALLET BALANCE + NONCE")

# Vitalik's public address — safe to use as test target
VITALIK = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"

checksummed = Web3.to_checksum_address(VITALIK)
balance_wei = w3.eth.get_balance(checksummed)
balance_eth = float(w3.from_wei(balance_wei, "ether"))
nonce       = w3.eth.get_transaction_count(checksummed)
code        = w3.eth.get_code(checksummed)
is_contract = code != b'' and len(code) > 2

ok(f"Address     : {checksummed}")
ok(f"Balance     : {balance_eth:.4f} ETH")
ok(f"Nonce       : {nonce:,}  (outgoing tx count)")
ok(f"Is contract : {is_contract}")

# ─────────────────────────────────────────────
# SECTION 3: DECODE TRANSACTION INPUT
# ─────────────────────────────────────────────

section("3. DECODE TRANSACTION INPUT DATA")

ERC20_ABI = json.loads("""
[
  {"name":"transfer",     "type":"function",
   "inputs":[{"name":"_to","type":"address"},{"name":"_value","type":"uint256"}],
   "outputs":[{"name":"","type":"bool"}]},
  {"name":"approve",      "type":"function",
   "inputs":[{"name":"_spender","type":"address"},{"name":"_value","type":"uint256"}],
   "outputs":[{"name":"","type":"bool"}]},
  {"name":"transferFrom", "type":"function",
   "inputs":[{"name":"_from","type":"address"},{"name":"_to","type":"address"},{"name":"_value","type":"uint256"}],
   "outputs":[{"name":"","type":"bool"}]}
]
""")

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

info("Known function selectors:")
for sel, name in KNOWN_SELECTORS.items():
    print(f"    {sel}  →  {name}")

# Find a real contract call tx in the latest block
info("\nSearching latest block for a contract interaction to decode...")

target_tx = None
for tx in block.transactions:
    if tx.input and len(tx.input) > 4 and tx.to:
        raw_input = tx.input if isinstance(tx.input, bytes) else bytes.fromhex(tx.input.hex())
        selector = "0x" + raw_input[:4].hex()
        if selector in KNOWN_SELECTORS:
            target_tx = tx
            break

if target_tx:
    raw_input = target_tx.input if isinstance(target_tx.input, bytes) else bytes.fromhex(target_tx.input.hex())
    selector  = "0x" + raw_input[:4].hex()
    ok(f"Found tx     : {target_tx.hash.hex()}")
    ok(f"From         : {target_tx['from']}")
    ok(f"To           : {target_tx.to}")
    ok(f"Selector     : {selector}")
    ok(f"Function     : {KNOWN_SELECTORS.get(selector, 'unknown')}")
    ok(f"Value (ETH)  : {float(w3.from_wei(target_tx.value, 'ether')):.6f}")

    # Try ERC-20 decode
    dummy = w3.eth.contract(
        address=Web3.to_checksum_address("0x0000000000000000000000000000000000000001"),
        abi=ERC20_ABI
    )
    try:
        func_obj, params = dummy.decode_function_input(target_tx.input)
        ok(f"Decoded fn   : {func_obj.fn_name}")
        for k, v in params.items():
            info(f"  param [{k}] = {v}")
    except Exception as e:
        info(f"ERC-20 decode skipped (tx uses different ABI): {e}")
else:
    # Fall back: just grab first tx with input and show selector
    for tx in block.transactions:
        if tx.input and len(tx.input) > 4 and tx.to:
            raw = tx.input if isinstance(tx.input, bytes) else bytes.fromhex(tx.input.hex())
            sel = "0x" + raw[:4].hex()
            ok(f"Contract call found  : {tx.hash.hex()}")
            ok(f"Selector             : {sel}")
            ok(f"Known               : {KNOWN_SELECTORS.get(sel, 'Not in known list')}")
            break

# Verify selector hashing works correctly
info("\nVerifying selector hashing:")
from eth_utils import keccak
for sig in ["transfer(address,uint256)", "approve(address,uint256)", "transferFrom(address,address,uint256)"]:
    computed = "0x" + keccak(text=sig)[:4].hex()
    expected = {"transfer(address,uint256)": "0xa9059cbb",
                "approve(address,uint256)": "0x095ea7b3",
                "transferFrom(address,address,uint256)": "0x23b872dd"}[sig]
    match = "✓" if computed == expected else "✗ MISMATCH"
    print(f"    {match}  {sig[:30]:30s}  →  {computed}")

# ─────────────────────────────────────────────
# SECTION 4: PARSE LOGS / EVENTS
# ─────────────────────────────────────────────

section("4. PARSE TRANSFER LOGS FROM A TRANSACTION RECEIPT")

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

ERC20_EVENT_ABI = json.loads("""
[
  {"anonymous":false,"name":"Transfer","type":"event",
   "inputs":[
     {"indexed":true, "name":"from",  "type":"address"},
     {"indexed":true, "name":"to",    "type":"address"},
     {"indexed":false,"name":"value", "type":"uint256"}
   ]}
]
""")

info("Searching latest block for a tx with Transfer event logs...")

log_tx = None
log_receipt = None

# Search through recent txs for one that has Transfer logs
for tx in block.transactions[:50]:
    try:
        receipt = w3.eth.get_transaction_receipt(tx.hash)
        for log in receipt.logs:
            if log.topics and "0x" + log.topics[0].hex() == TRANSFER_TOPIC:
                log_tx      = tx
                log_receipt = receipt
                break
        if log_tx:
            break
    except Exception:
        continue

if log_receipt:
    ok(f"Transaction  : {log_tx.hash.hex()}")
    ok(f"Total logs   : {len(log_receipt.logs)}")

    transfer_logs = [
        l for l in log_receipt.logs
        if l.topics and "0x" + l.topics[0].hex() == TRANSFER_TOPIC
    ]
    ok(f"Transfer logs: {len(transfer_logs)}")

    for i, log in enumerate(transfer_logs):
        contract_addr = log.address
        erc20 = w3.eth.contract(address=contract_addr, abi=ERC20_EVENT_ABI)
        try:
            decoded = erc20.events.Transfer().process_log(log)
            from_addr = decoded.args["from"]
            to_addr   = decoded.args["to"]
            value_raw = decoded.args["value"]
            info(f"  Transfer #{i+1}:")
            info(f"    Token contract : {contract_addr}")
            info(f"    From           : {from_addr}")
            info(f"    To             : {to_addr}")
            info(f"    Value (raw)    : {value_raw}")
            info(f"    Value (18 dec) : {value_raw / 1e18:.6f}")
        except Exception as e:
            warn(f"  Log #{i+1} decode error: {e}")
            info(f"    Raw topics: {[t.hex() for t in log.topics]}")
else:
    warn("No Transfer logs found in first 50 txs of this block (unusual — try again)")

# ─────────────────────────────────────────────
# SECTION 5: ETHERSCAN API
# ─────────────────────────────────────────────

section("5. ETHERSCAN API — WALLET TRANSACTION HISTORY")

ETHERSCAN_KEY = os.getenv("ETHERSCAN_API_KEY")
BASE_URL = "https://api.etherscan.io/v2/api"

def etherscan_get(params: dict) -> dict:
    params["apikey"] = ETHERSCAN_KEY
    params["chainid"] = 1          # V2 requires chain ID — 1 = Ethereum mainnet
    time.sleep(0.25)  # rate limit: 4 req/sec max on free tier
    r = requests.get(BASE_URL, params=params, timeout=15)
    r.raise_for_status()
    return r.json()

# Use Vitalik as test target — well known, lots of data
TARGET = VITALIK

info(f"Pulling transactions for {TARGET[:12]}...")

# Normal transactions
resp = etherscan_get({
    "module": "account", "action": "txlist",
    "address": TARGET, "startblock": 0, "endblock": 99999999,
    "sort": "asc", "offset": 100, "page": 1,
})

normal_txs = resp.get("result", [])
if isinstance(normal_txs, list) and normal_txs:
    df_normal = pd.DataFrame(normal_txs)
    df_normal["timeStamp"] = pd.to_datetime(df_normal["timeStamp"].astype(int), unit="s", utc=True)
    df_normal["value_eth"] = df_normal["value"].astype(float) / 1e18
    df_normal["from"]      = df_normal["from"].str.lower()
    df_normal["to"]        = df_normal["to"].str.lower()

    ok(f"Normal txs fetched   : {len(df_normal)}")
    ok(f"First activity       : {df_normal['timeStamp'].min()}")
    ok(f"Last activity        : {df_normal['timeStamp'].max()}")
    ok(f"Total ETH out        : {df_normal[df_normal['from']==TARGET.lower()]['value_eth'].sum():.4f}")
    ok(f"Total ETH in         : {df_normal[df_normal['to']==TARGET.lower()]['value_eth'].sum():.4f}")
    ok(f"Unique counterparties: {pd.concat([df_normal['from'], df_normal['to']]).nunique()}")
    ok(f"Failed txs           : {(df_normal['isError'] == '1').sum()}")
else:
    warn(f"No normal txs returned. Response: {resp.get('message')}")

# ERC-20 transfers
resp2 = etherscan_get({
    "module": "account", "action": "tokentx",
    "address": TARGET, "startblock": 0, "endblock": 99999999,
    "sort": "asc", "offset": 100, "page": 1,
})

erc20_txs = resp2.get("result", [])
if isinstance(erc20_txs, list) and erc20_txs:
    df_erc20 = pd.DataFrame(erc20_txs)
    df_erc20["timeStamp"] = pd.to_datetime(df_erc20["timeStamp"].astype(int), unit="s", utc=True)
    df_erc20["value_norm"] = df_erc20.apply(
        lambda r: float(r["value"]) / (10 ** int(r["tokenDecimal"])), axis=1
    )
    ok(f"ERC-20 transfers     : {len(df_erc20)}")
    ok(f"Unique tokens        : {df_erc20['tokenSymbol'].nunique()}")
    info("  Top tokens by transfer count:")
    top_tokens = df_erc20["tokenSymbol"].value_counts().head(5)
    for token, count in top_tokens.items():
        print(f"    {token:10s}  {count} transfers")
else:
    warn(f"No ERC-20 txs returned.")

# Internal transactions
resp3 = etherscan_get({
    "module": "account", "action": "txlistinternal",
    "address": TARGET, "startblock": 0, "endblock": 99999999,
    "sort": "asc", "offset": 100, "page": 1,
})

internal_txs = resp3.get("result", [])
if isinstance(internal_txs, list) and internal_txs:
    df_internal = pd.DataFrame(internal_txs)
    df_internal["value_eth"] = df_internal["value"].astype(float) / 1e18
    ok(f"Internal txs         : {len(df_internal)}")
    ok(f"Internal ETH in      : {df_internal[df_internal['to'].str.lower()==TARGET.lower()]['value_eth'].sum():.4f}")
else:
    warn("No internal txs returned.")

# ─────────────────────────────────────────────
# SECTION 6: COUNTERPARTY ANALYSIS
# ─────────────────────────────────────────────

section("6. COUNTERPARTY ANALYSIS")

if 'df_normal' in dir() and not df_normal.empty:
    addr = TARGET.lower()

    sent     = df_normal[df_normal["from"] == addr]
    received = df_normal[df_normal["to"]   == addr]

    info("Top 5 recipients (by ETH value sent):")
    top_recipients = (
        sent.groupby("to")["value_eth"].sum()
        .sort_values(ascending=False)
        .head(5)
    )
    for address, eth in top_recipients.items():
        print(f"    {address}  →  {eth:.4f} ETH")

    info("\nTop 5 funders (by ETH value received):")
    top_funders = (
        received.groupby("from")["value_eth"].sum()
        .sort_values(ascending=False)
        .head(5)
    )
    for address, eth in top_funders.items():
        print(f"    {address}  →  {eth:.4f} ETH")

    # Transaction burst check
    info("\nTransaction timeline (monthly buckets):")
    df_normal_indexed = df_normal.copy().set_index("timeStamp")
    monthly = df_normal_indexed.resample("ME").size()
    for period, count in monthly.tail(6).items():
        bar = "█" * min(count, 40)
        print(f"    {period.strftime('%Y-%m')}  {bar}  ({count})")
else:
    warn("Skipping counterparty analysis — no normal tx data available.")

# ─────────────────────────────────────────────
# SECTION 7: GRAPH STRUCTURE PREVIEW
# ─────────────────────────────────────────────

section("7. GRAPH STRUCTURE (NetworkX)")

try:
    import networkx as nx

    if 'df_normal' in dir() and not df_normal.empty:
        G = nx.DiGraph()

        edge_data = (
            df_normal[df_normal["isError"] == "0"]
            .groupby(["from", "to"])
            .agg(weight=("value_eth", "sum"), tx_count=("hash", "count"))
            .reset_index()
        )

        for _, row in edge_data.iterrows():
            if row["to"]:
                G.add_edge(row["from"], row["to"],
                           weight=row["weight"], tx_count=row["tx_count"])

        ok(f"Nodes : {G.number_of_nodes()}")
        ok(f"Edges : {G.number_of_edges()}")

        in_deg  = sorted(G.in_degree(),  key=lambda x: x[1], reverse=True)[:3]
        out_deg = sorted(G.out_degree(), key=lambda x: x[1], reverse=True)[:3]

        info("Top 3 nodes by in-degree (most received from):")
        for node, deg in in_deg:
            print(f"    {node}  in-degree={deg}")

        info("Top 3 nodes by out-degree (most sent to):")
        for node, deg in out_deg:
            print(f"    {node}  out-degree={deg}")
    else:
        warn("Skipping graph section — no tx data.")
except ImportError:
    warn("networkx not installed. Run: pip install networkx")

# ─────────────────────────────────────────────
# DONE
# ─────────────────────────────────────────────

section("ALL TESTS COMPLETE")
print("""
Next steps:
  - If all sections show [OK], your environment is fully working.
  - If any section shows [!!], check the warning message.
  - Common fixes:
      pip install eth-utils networkx pandas requests python-dotenv web3
""")