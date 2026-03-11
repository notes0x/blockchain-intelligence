"""
investigation_toolkit.py
========================
Reusable analysis utilities for on-chain investigations.

This file is your analytical knowledge base. Import it in any notebook
or script during an investigation. Every function here is designed to
answer a specific question an analyst asks during a real case.

SECTIONS:
    1.  Address Validation & Classification
    2.  Label Lookup & Enrichment
    3.  Transaction DataFrame Auditing
    4.  Flow Analysis
    5.  Counterparty Analysis
    6.  Temporal Analysis
    7.  Cluster & Vanity Address Detection
    8.  Token Analysis
    9.  Graph Analysis
    10. Cross-Chain Correlation
    11. Report Generation
    12. Quick Investigation Launcher

Usage:
    from investigation_toolkit import *
    
    # Quick label check
    check_address("0xd90e2f925da726b50c4ed8d0fb90ad053324f31b")
    
    # Load CSVs from a wallet investigator run
    data = load_investigation("0x058365...eEF3")
    
    # Full flow summary
    flow_summary(data["normal"], "0xTARGET")
    
    # Validate a result looks correct
    audit_dataframe(data["normal"])
"""

import os
import re
import sys
import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict, Counter

import pandas as pd
import numpy as np
import networkx as nx
from web3 import Web3

# ── Import shared intelligence from wallet_investigator ───────────
sys.path.insert(0, str(Path(__file__).parent))
from wallet_investigator import KNOWN_LABELS, KNOWN_SELECTORS, CHAIN_CONFIG

pd.set_option("display.max_columns",  None)
pd.set_option("display.max_rows",     100)
pd.set_option("display.float_format", "{:.6f}".format)
pd.set_option("display.width",        200)


# ═════════════════════════════════════════════════════════════════
# 1. ADDRESS VALIDATION & CLASSIFICATION
# ═════════════════════════════════════════════════════════════════

def is_valid_address(address: str) -> bool:
    """Check if a string is a valid Ethereum address."""
    return bool(re.match(r"^0x[0-9a-fA-F]{40}$", address))


def checksum(address: str) -> str:
    """Return EIP-55 checksummed address. Raises if invalid."""
    if not is_valid_address(address):
        raise ValueError(f"Invalid address: {address}")
    return Web3.to_checksum_address(address)


def check_address(address: str) -> dict:
    """
    One-stop address classifier. Checks format validity,
    known labels, category, and vanity pattern.

    Example:
        check_address("0xd90e2f925da726b50c4ed8d0fb90ad053324f31b")
    """
    result = {
        "address":      address,
        "valid":        is_valid_address(address),
        "checksummed":  None,
        "label":        None,
        "category":     None,
        "is_cex":       False,
        "is_defi":      False,
        "is_mixer":     False,
        "is_bridge":    False,
        "vanity_prefix": detect_vanity_prefix(address),
        "in_known_labels": False,
    }

    if not result["valid"]:
        print(f"[!!] INVALID ADDRESS: {address}")
        return result

    result["checksummed"] = Web3.to_checksum_address(address)
    addr                  = address.lower()

    if addr in KNOWN_LABELS:
        entry                    = KNOWN_LABELS[addr]
        result["label"]          = entry["label"]
        result["category"]       = entry["category"]
        result["is_cex"]         = entry["category"] == "cex"
        result["is_defi"]        = entry["category"] == "defi"
        result["is_mixer"]       = entry["category"] == "mixer"
        result["is_bridge"]      = entry["category"] == "bridge"
        result["in_known_labels"] = True

    # Print summary
    cat_icon = {
        "cex": "🏦", "defi": "🔄", "mixer": "🔴",
        "bridge": "🌉", None: "❓"
    }.get(result["category"], "❓")

    print(f"\n{'─'*55}")
    print(f"  Address   : {result['checksummed']}")
    print(f"  Valid     : {'✅' if result['valid'] else '❌'}")
    print(f"  Label     : {result['label'] or 'Unknown'} {cat_icon}")
    print(f"  Category  : {result['category'] or 'Unknown'}")
    print(f"  Vanity    : {result['vanity_prefix'] or 'None detected'}")
    print(f"{'─'*55}\n")

    return result


def batch_check_addresses(addresses: list[str]) -> pd.DataFrame:
    """
    Check a list of addresses against KNOWN_LABELS.
    Returns a DataFrame — useful for checking all counterparties at once.

    Example:
        addrs = df["to"].unique().tolist()
        batch_check_addresses(addrs)
    """
    rows = []
    for addr in addresses:
        addr = addr.lower() if addr else ""
        info = KNOWN_LABELS.get(addr, {})
        rows.append({
            "address":  addr,
            "label":    info.get("label"),
            "category": info.get("category"),
            "known":    bool(info),
        })

    result = pd.DataFrame(rows)
    known  = result["known"].sum()
    print(f"[+] Checked {len(addresses):,} addresses — "
          f"{known} known ({known/len(addresses)*100:.1f}%)")
    return result.sort_values("known", ascending=False).reset_index(drop=True)


def lookup_label(address: str) -> str:
    """
    Fast single-address label lookup. Returns label string or address if unknown.

    Example:
        lookup_label("0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad")
        # Returns: "Uniswap Universal Router"
    """
    return KNOWN_LABELS.get(address.lower(), {}).get("label", address)


def lookup_selector(selector: str) -> str:
    """
    Decode a 4-byte function selector to human-readable name.

    Example:
        lookup_selector("0xa9059cbb")
        # Returns: "transfer(address,uint256)"
    """
    return KNOWN_SELECTORS.get(selector.lower(), f"unknown ({selector})")


def find_unknown_addresses(df: pd.DataFrame,
                           cols: list[str] = None) -> pd.DataFrame:
    """
    Find all addresses in a DataFrame that are NOT in KNOWN_LABELS.
    These are candidates for manual lookup and labeling.

    Example:
        unknowns = find_unknown_addresses(normal_df)
    """
    cols     = cols or [c for c in ["from", "to"] if c in df.columns]
    all_addr = pd.concat([df[c] for c in cols]).dropna().str.lower().unique()
    unknown  = [a for a in all_addr if a not in KNOWN_LABELS]

    result = pd.DataFrame({"address": unknown})
    print(f"[+] {len(unknown):,} unknown addresses out of {len(all_addr):,} total "
          f"({len(all_addr)-len(unknown)} known)")
    return result


# ═════════════════════════════════════════════════════════════════
# 2. LABEL LOOKUP & ENRICHMENT
# ═════════════════════════════════════════════════════════════════

def enrich_addresses(df: pd.DataFrame,
                     cols: list[str] = None) -> pd.DataFrame:
    """
    Add label columns to any DataFrame containing address columns.
    Non-destructive — appends new columns, doesn't modify originals.

    Example:
        normal_enriched = enrich_addresses(normal_df, cols=["from", "to"])
    """
    df   = df.copy()
    cols = cols or [c for c in ["from", "to", "address"] if c in df.columns]

    for col in cols:
        df[f"{col}_label"]    = df[col].str.lower().map(
            lambda a: KNOWN_LABELS.get(a, {}).get("label")
        )
        df[f"{col}_category"] = df[col].str.lower().map(
            lambda a: KNOWN_LABELS.get(a, {}).get("category")
        )

    return df


def add_label(address: str, label: str, category: str) -> None:
    """
    Add a new address to KNOWN_LABELS at runtime.
    Use this during an investigation when you identify an unknown address.
    Remember to also add it permanently to wallet_investigator.py.

    Categories: cex | defi | bridge | mixer | other

    Example:
        add_label("0xf70da978...", "Relay Solver", "bridge")
    """
    addr = address.lower()
    if not is_valid_address(address):
        print(f"[!!] Invalid address: {address}")
        return

    KNOWN_LABELS[addr] = {"label": label, "category": category}
    print(f"[+] Added: {addr} → {label} ({category})")
    print(f"    Remember to add this permanently to wallet_investigator.py")


def label_summary() -> pd.DataFrame:
    """
    Print a summary of all labels in KNOWN_LABELS by category.

    Example:
        label_summary()
    """
    rows = [{"address": addr, **info} for addr, info in KNOWN_LABELS.items()]
    df   = pd.DataFrame(rows)
    summary = df.groupby("category").agg(
        count=("address", "count"),
        labels=("label", lambda x: ", ".join(sorted(x)[:5]) + ("..." if len(x) > 5 else ""))
    ).reset_index()

    print(f"\n  KNOWN LABELS SUMMARY ({len(KNOWN_LABELS)} total)")
    print(f"  {'─'*55}")
    for _, row in summary.iterrows():
        print(f"  {row['category']:10s}  {row['count']:3d}  {row['labels']}")
    print()
    return df


# ═════════════════════════════════════════════════════════════════
# 3. TRANSACTION DATAFRAME AUDITING
# ═════════════════════════════════════════════════════════════════

def audit_dataframe(df: pd.DataFrame, name: str = "DataFrame") -> dict:
    """
    Validate a transaction DataFrame for common data quality issues.
    Run this after loading CSVs to confirm data integrity.

    Checks:
        - Row count and column presence
        - Duplicate transaction hashes
        - Null values in critical columns
        - Zero-value transactions
        - Failed transactions (isError=1)
        - Date range sanity

    Example:
        audit_dataframe(normal_df, "normal transactions")
    """
    issues  = []
    results = {}

    print(f"\n  AUDIT: {name}")
    print(f"  {'─'*50}")
    print(f"  Rows      : {len(df):,}")
    print(f"  Columns   : {list(df.columns)}")

    # Duplicate hashes
    if "hash" in df.columns:
        dupes = df["hash"].duplicated().sum()
        results["duplicate_hashes"] = dupes
        if dupes > 0:
            issues.append(f"⚠️  {dupes} duplicate transaction hashes")
        else:
            print(f"  Duplicates: ✅ None")

    # Null checks
    critical_cols = [c for c in ["hash", "from", "to", "timeStamp"] if c in df.columns]
    for col in critical_cols:
        nulls = df[col].isna().sum()
        if nulls > 0:
            issues.append(f"⚠️  {nulls} nulls in column '{col}'")

    # Failed transactions
    if "isError" in df.columns:
        failed = (df["isError"] == 1).sum()
        results["failed_txs"] = failed
        pct    = failed / len(df) * 100
        print(f"  Failed txs: {failed:,} ({pct:.1f}%)")
        if pct > 20:
            issues.append(f"⚠️  High failure rate: {pct:.1f}% of transactions failed")

    # Zero value transactions
    val_col = next((c for c in ["value_eth", "value_norm"] if c in df.columns), None)
    if val_col:
        zeros = (df[val_col] == 0).sum()
        results["zero_value_txs"] = zeros
        print(f"  Zero value: {zeros:,} ({zeros/len(df)*100:.1f}%)")

    # Date range
    if "timeStamp" in df.columns:
        ts = pd.to_datetime(df["timeStamp"], utc=True, errors="coerce")
        print(f"  Date range: {ts.min()} → {ts.max()}")
        future = (ts > pd.Timestamp.now(tz="UTC")).sum()
        if future > 0:
            issues.append(f"⚠️  {future} transactions with future timestamps")

    # Value sanity — check for impossibly large values
    if val_col and df[val_col].max() > 1_000_000:
        issues.append(f"⚠️  Max value {df[val_col].max():.2f} — possible decimal error")

    # Results
    results["issues"] = issues
    if issues:
        print(f"\n  ISSUES FOUND:")
        for issue in issues:
            print(f"    {issue}")
    else:
        print(f"  Quality   : ✅ No issues found")

    print()
    return results


def load_investigation(folder: str,
                       base_dir: str = None) -> dict[str, pd.DataFrame]:
    """
    Load all CSV outputs from a wallet_investigator run into DataFrames.
    Pass either the full folder path or just the short address format.

    Example:
        data = load_investigation("0x058365...eEF3")
        data = load_investigation("/full/path/to/0x058365...eEF3")
    """
    if base_dir:
        folder_path = Path(base_dir) / folder
    else:
        folder_path = Path(folder)
        if not folder_path.exists():
            # Try current directory
            folder_path = Path(".") / folder

    if not folder_path.exists():
        raise FileNotFoundError(f"Investigation folder not found: {folder_path}")

    data    = {}
    csvs    = list(folder_path.glob("*.csv"))
    print(f"\n[+] Loading investigation from: {folder_path}")

    for csv_path in sorted(csvs):
        name = csv_path.stem
        # Extract type from filename (normal / internal / erc20)
        for key in ["normal", "internal", "erc20"]:
            if key in name:
                df = pd.read_csv(csv_path)
                if "timeStamp" in df.columns:
                    df["timeStamp"] = pd.to_datetime(
                        df["timeStamp"], utc=True, errors="coerce"
                    )
                data[key] = df
                print(f"  [OK] {key:10s}: {len(df):,} rows  ← {csv_path.name}")
                break

    if not data:
        raise ValueError(f"No CSVs found in {folder_path}")

    return data


# ═════════════════════════════════════════════════════════════════
# 4. FLOW ANALYSIS
# ═════════════════════════════════════════════════════════════════

def flow_summary(df: pd.DataFrame, target: str,
                 val_col: str = "value_eth") -> dict:
    """
    Complete ETH/token flow summary for a target address.
    Answers: how much came in, went out, what was retained, fees paid.

    Example:
        flow_summary(normal_df, "0xTARGET")
    """
    addr   = target.lower()
    df     = df.copy()

    inflow  = df[df["direction"] == "in"][val_col].sum()
    outflow = df[df["direction"] == "out"][val_col].sum()
    net     = inflow - outflow
    fees    = df[df["from"] == addr].get("txFee_eth", pd.Series(0)).sum()

    passthrough = min(inflow, outflow) / max(inflow, outflow) if max(inflow, outflow) > 0 else 0

    result = {
        "total_in":          inflow,
        "total_out":         outflow,
        "net_retained":      net,
        "fees_paid":         fees,
        "passthrough_ratio": passthrough,
        "tx_count":          len(df),
        "in_count":          (df["direction"] == "in").sum(),
        "out_count":         (df["direction"] == "out").sum(),
    }

    token = "ETH" if val_col == "value_eth" else "tokens"
    print(f"\n  FLOW SUMMARY — {addr[:20]}...")
    print(f"  {'─'*45}")
    print(f"  Total In         : {inflow:>14.4f} {token}")
    print(f"  Total Out        : {outflow:>14.4f} {token}")
    print(f"  Net Retained     : {net:>14.4f} {token}")
    print(f"  Fees Paid        : {fees:>14.6f} ETH")
    print(f"  Passthrough Ratio: {passthrough:>14.1%}")
    print(f"  Transactions     : {len(df):>14,}")
    print(f"  In / Out         : {result['in_count']:,} in / {result['out_count']:,} out")

    if passthrough > 0.90:
        print(f"\n  ⚠️  HIGH PASSTHROUGH — {passthrough:.1%} of inflows forwarded out")
    print()
    return result


def net_flow_by_address(df: pd.DataFrame,
                        target: str,
                        val_col: str = "value_eth",
                        top_n: int = 20) -> pd.DataFrame:
    """
    Net ETH flow per counterparty — positive means they sent more than received.
    Identifies who funded the wallet vs who was paid.

    Example:
        net_flow_by_address(normal_df, "0xTARGET", top_n=20)
    """
    addr    = target.lower()
    records = defaultdict(lambda: {"in": 0.0, "out": 0.0, "tx_count": 0})

    for _, tx in df.iterrows():
        val = tx.get(val_col, 0)
        if tx["from"] == addr and tx["to"]:
            records[tx["to"]]["out"]      += val
            records[tx["to"]]["tx_count"] += 1
        elif tx["to"] == addr and tx["from"]:
            records[tx["from"]]["in"]      += val
            records[tx["from"]]["tx_count"] += 1

    rows = []
    for cp, v in records.items():
        rows.append({
            "address":        cp,
            "label":          lookup_label(cp),
            "eth_in":         v["in"],
            "eth_out":        v["out"],
            "net":            v["in"] - v["out"],
            "tx_count":       v["tx_count"],
            "is_bidirectional": v["in"] > 0 and v["out"] > 0,
        })

    result = (pd.DataFrame(rows)
                .sort_values("net", ascending=False)
                .reset_index(drop=True))
    return result.head(top_n)


def trace_specific_flow(df: pd.DataFrame,
                        from_addr: str,
                        to_addr: str) -> pd.DataFrame:
    """
    Extract all transactions between exactly two addresses.
    Use this to verify a suspected funding relationship.

    Example:
        trace_specific_flow(normal_df, "0xFUNDER", "0xTARGET")
    """
    f   = from_addr.lower()
    t   = to_addr.lower()
    result = df[
        ((df["from"] == f) & (df["to"] == t)) |
        ((df["from"] == t) & (df["to"] == f))
    ].copy()

    val_col = "value_eth" if "value_eth" in result.columns else "value_norm"
    print(f"\n  FLOW: {f[:16]}... → {t[:16]}...")
    print(f"  Transactions : {len(result):,}")
    if not result.empty:
        print(f"  Total value  : {result[val_col].sum():.4f}")
        print(f"  First        : {result['timeStamp'].min()}")
        print(f"  Last         : {result['timeStamp'].max()}")
    print()
    return result


def large_transactions(df: pd.DataFrame,
                       val_col: str = "value_eth",
                       top_n: int = 10) -> pd.DataFrame:
    """
    Return the largest transactions by value.
    Use this to identify significant funding events.

    Example:
        large_transactions(normal_df, top_n=10)
    """
    cols = ["hash", "timeStamp", "from", "to", val_col, "direction"]
    cols = [c for c in cols if c in df.columns]

    result = df.nlargest(top_n, val_col)[cols].copy()
    result["from_label"] = result["from"].map(lookup_label)
    result["to_label"]   = result["to"].map(lookup_label)
    return result


# ═════════════════════════════════════════════════════════════════
# 5. COUNTERPARTY ANALYSIS
# ═════════════════════════════════════════════════════════════════

def classify_counterparties(df: pd.DataFrame,
                             target: str) -> pd.DataFrame:
    """
    Classify all counterparties by their known category.
    Breaks down who the wallet interacts with — cex, defi, mixer, unknown.

    Example:
        classify_counterparties(normal_df, "0xTARGET")
    """
    addr = target.lower()
    cps  = set()

    for _, tx in df.iterrows():
        if tx.get("from") == addr and tx.get("to"):
            cps.add(tx["to"])
        elif tx.get("to") == addr and tx.get("from"):
            cps.add(tx["from"])

    rows = []
    for cp in cps:
        info = KNOWN_LABELS.get(cp.lower(), {})
        rows.append({
            "address":  cp,
            "label":    info.get("label", "Unknown"),
            "category": info.get("category", "unknown"),
        })

    result   = pd.DataFrame(rows)
    summary  = result["category"].value_counts()

    print(f"\n  COUNTERPARTY CLASSIFICATION — {len(cps)} unique")
    print(f"  {'─'*40}")
    for cat, count in summary.items():
        icon = {"cex": "🏦", "defi": "🔄", "mixer": "🔴",
                "bridge": "🌉", "unknown": "❓"}.get(cat, "❓")
        print(f"  {icon} {cat:10s}: {count:4d} ({count/len(cps)*100:.1f}%)")
    print()
    return result


def find_mixer_interactions(normal_df: pd.DataFrame,
                            internal_df: pd.DataFrame = None) -> pd.DataFrame:
    """
    Scan both normal and internal transactions for mixer interactions.
    Returns all transactions touching known mixer addresses.

    Example:
        find_mixer_interactions(normal_df, internal_df)
    """
    mixers  = {a for a, i in KNOWN_LABELS.items() if i.get("category") == "mixer"}
    results = []

    for df, source in [(normal_df, "normal"),
                       (internal_df, "internal")]:
        if df is None or df.empty:
            continue
        for _, tx in df.iterrows():
            matched = None
            if tx.get("from", "").lower() in mixers:
                matched = tx["from"].lower()
            elif tx.get("to", "").lower() in mixers:
                matched = tx["to"].lower()
            if matched:
                results.append({
                    "source":       source,
                    "hash":         tx.get("hash"),
                    "timeStamp":    tx.get("timeStamp"),
                    "direction":    tx.get("direction"),
                    "mixer":        KNOWN_LABELS[matched]["label"],
                    "value":        tx.get("value_eth", 0),
                })

    if not results:
        print("  ✅ No mixer interactions found")
        return pd.DataFrame()

    result = pd.DataFrame(results)
    print(f"\n  🔴 MIXER INTERACTIONS FOUND: {len(result)}")
    for _, r in result.iterrows():
        print(f"    [{r['source']}] {r['direction']} {r['value']:.4f} ETH "
              f"← {r['mixer']} on {str(r['timeStamp'])[:10]}")
    print()
    return result


def bidirectional_relationships(df: pd.DataFrame,
                                target: str) -> pd.DataFrame:
    """
    Find counterparties that BOTH sent to AND received from the target.
    Bidirectional flows in criminal wallets are rare and significant.

    Example:
        bidirectional_relationships(normal_df, "0xTARGET")
    """
    addr    = target.lower()
    sent_to = set(df[df["from"] == addr]["to"].str.lower().dropna())
    rcvd_fm = set(df[df["to"] == addr]["from"].str.lower().dropna())
    bidir   = sent_to & rcvd_fm

    rows = []
    for cp in bidir:
        sent = df[(df["from"] == addr) & (df["to"] == cp)]
        recv = df[(df["to"] == addr) & (df["from"] == cp)]
        val  = "value_eth" if "value_eth" in df.columns else "value_norm"
        rows.append({
            "address":      cp,
            "label":        lookup_label(cp),
            "eth_sent":     sent[val].sum(),
            "eth_received": recv[val].sum(),
            "sent_count":   len(sent),
            "recv_count":   len(recv),
        })

    result = pd.DataFrame(rows)
    print(f"\n  Bidirectional relationships: {len(result)}")
    if not result.empty:
        print(result.to_string(index=False))
    print()
    return result


# ═════════════════════════════════════════════════════════════════
# 6. TEMPORAL ANALYSIS
# ═════════════════════════════════════════════════════════════════

def activity_timeline(df: pd.DataFrame,
                      freq: str = "W") -> pd.DataFrame:
    """
    Aggregate transaction activity over time.
    freq: 'D' daily, 'W' weekly, 'ME' monthly

    Example:
        activity_timeline(normal_df, freq="W")
    """
    if df.empty or "timeStamp" not in df.columns:
        return pd.DataFrame()

    df_ts = df.set_index("timeStamp").copy()
    val   = "value_eth" if "value_eth" in df.columns else "value_norm"

    ts = pd.DataFrame({
        "tx_count":  df_ts.resample(freq).size(),
        "vol_in":    df_ts[df_ts["direction"] == "in"].resample(freq)[val].sum(),
        "vol_out":   df_ts[df_ts["direction"] == "out"].resample(freq)[val].sum(),
    }).fillna(0)

    ts["net_flow"] = ts["vol_in"] - ts["vol_out"]
    return ts


def detect_coordinated_timing(dfs: dict[str, pd.DataFrame],
                               window_minutes: int = 30) -> pd.DataFrame:
    """
    Check if multiple wallets transacted within the same time window.
    Coordinated timing across wallets suggests operational control.

    dfs: dict mapping wallet_address → normal_df

    Example:
        detect_coordinated_timing({
            "0xWALLET1": df1,
            "0xWALLET2": df2,
        }, window_minutes=30)
    """
    all_events = []
    for wallet, df in dfs.items():
        if df.empty:
            continue
        for _, tx in df.iterrows():
            all_events.append({
                "wallet":    wallet,
                "hash":      tx.get("hash"),
                "timeStamp": tx.get("timeStamp"),
                "value":     tx.get("value_eth", 0),
                "direction": tx.get("direction"),
            })

    if not all_events:
        return pd.DataFrame()

    events = pd.DataFrame(all_events).sort_values("timeStamp")
    events["ts_unix"] = events["timeStamp"].astype(np.int64) // 1_000_000_000
    window = window_minutes * 60

    coordinated = []
    for i, row in events.iterrows():
        t       = row["ts_unix"]
        nearby  = events[
            (events["ts_unix"] >= t) &
            (events["ts_unix"] <= t + window) &
            (events["wallet"] != row["wallet"])
        ]
        if not nearby.empty:
            wallets = set(nearby["wallet"].tolist() + [row["wallet"]])
            coordinated.append({
                "window_start": row["timeStamp"],
                "wallets":      list(wallets),
                "wallet_count": len(wallets),
                "tx_count":     len(nearby) + 1,
            })

    if not coordinated:
        print("  No coordinated timing detected.")
        return pd.DataFrame()

    result = (pd.DataFrame(coordinated)
                .drop_duplicates(subset="window_start")
                .sort_values("wallet_count", ascending=False)
                .reset_index(drop=True))

    print(f"\n  ⚠️  {len(result)} coordinated timing windows detected")
    return result


def transaction_velocity(df: pd.DataFrame) -> dict:
    """
    Compute transaction speed metrics.
    Very low median intervals suggest scripted/automated operation.

    Example:
        transaction_velocity(normal_df)
    """
    if len(df) < 2:
        return {}

    df = df.sort_values("timeStamp").copy()
    df["ts"] = df["timeStamp"].astype(np.int64) // 1_000_000_000
    intervals = df["ts"].diff().dropna()

    result = {
        "total_txs":        len(df),
        "median_interval_s": float(intervals.median()),
        "min_interval_s":   float(intervals.min()),
        "max_interval_s":   float(intervals.max()),
        "std_interval_s":   float(intervals.std()),
        "txs_under_1s":     int((intervals < 1).sum()),
        "txs_under_10s":    int((intervals < 10).sum()),
        "txs_under_30s":    int((intervals < 30).sum()),
        "likely_automated": float(intervals.median()) < 30,
    }

    print(f"\n  TRANSACTION VELOCITY")
    print(f"  {'─'*40}")
    print(f"  Median interval : {result['median_interval_s']:.1f}s")
    print(f"  Min interval    : {result['min_interval_s']:.1f}s")
    print(f"  Txs under 1s    : {result['txs_under_1s']:,}")
    print(f"  Txs under 30s   : {result['txs_under_30s']:,}")
    print(f"  Likely automated: {'⚠️  YES' if result['likely_automated'] else '✅ No'}")
    print()
    return result


def find_burst_windows(df: pd.DataFrame,
                       window_minutes: int = 60,
                       threshold: int = 5) -> pd.DataFrame:
    """
    Find time windows with unusually high transaction density.
    Returns each burst window with count, volume, and start time.

    Example:
        bursts = find_burst_windows(normal_df, window_minutes=60, threshold=10)
    """
    if df.empty:
        return pd.DataFrame()

    df     = df.sort_values("timeStamp").copy()
    df["ts"] = df["timeStamp"].astype(np.int64) // 1_000_000_000
    window   = window_minutes * 60
    val_col  = "value_eth" if "value_eth" in df.columns else "value_norm"
    bursts   = []

    for _, row in df.iterrows():
        t        = row["ts"]
        wdf      = df[(df["ts"] >= t) & (df["ts"] < t + window)]
        if len(wdf) >= threshold:
            bursts.append({
                "window_start":  row["timeStamp"],
                "tx_count":      len(wdf),
                "volume":        wdf[val_col].sum(),
                "unique_peers":  pd.concat([wdf["from"], wdf["to"]]).nunique(),
                "directions":    wdf["direction"].value_counts().to_dict(),
            })

    if not bursts:
        return pd.DataFrame()

    return (pd.DataFrame(bursts)
              .drop_duplicates(subset="window_start")
              .sort_values("tx_count", ascending=False)
              .reset_index(drop=True))


# ═════════════════════════════════════════════════════════════════
# 7. CLUSTER & VANITY ADDRESS DETECTION
# ═════════════════════════════════════════════════════════════════

def detect_vanity_prefix(address: str, min_len: int = 4) -> str | None:
    """
    Detect if an address has a vanity prefix (repeated/meaningful characters).
    Vanity addresses indicate the operator has computational resources
    and planned their infrastructure deliberately.

    Example:
        detect_vanity_prefix("0xd6df211234...")
        # Returns: "d6df" (repeated pattern detected)
    """
    if not is_valid_address(address):
        return None

    body = address[2:].lower()  # strip 0x

    # Check for repeated prefix pattern (e.g. 0xd6d, 0x5fcb)
    for length in range(8, min_len - 1, -1):
        prefix = body[:length]
        # Check if prefix appears unusually structured
        if len(set(prefix)) <= length // 2:
            return prefix

    # Check for leading zeros (common vanity target)
    zeros = len(body) - len(body.lstrip("0"))
    if zeros >= min_len:
        return "0" * zeros

    return None


def find_vanity_clusters(addresses: list[str],
                         prefix_len: int = 4) -> pd.DataFrame:
    """
    Group addresses by shared prefix to identify vanity clusters.
    Wallets sharing a prefix were likely generated by the same operator.

    Example:
        addrs = counterparties_df["address"].tolist()
        find_vanity_clusters(addrs)
    """
    clusters = defaultdict(list)
    for addr in addresses:
        if not is_valid_address(addr):
            continue
        prefix = addr[2:2 + prefix_len].lower()
        clusters[prefix].append(addr.lower())

    rows = []
    for prefix, addrs in clusters.items():
        if len(addrs) >= 2:
            rows.append({
                "prefix":  f"0x{prefix}",
                "count":   len(addrs),
                "addresses": addrs,
            })

    if not rows:
        print("  No vanity clusters found.")
        return pd.DataFrame()

    result = (pd.DataFrame(rows)
                .sort_values("count", ascending=False)
                .reset_index(drop=True))

    print(f"\n  VANITY CLUSTERS ({len(result)} found)")
    print(f"  {'─'*40}")
    for _, row in result.iterrows():
        print(f"  Prefix 0x{row['prefix'][2:]}  →  {row['count']} addresses")
        for addr in row["addresses"][:5]:
            print(f"    {addr}")
        if len(row["addresses"]) > 5:
            print(f"    ... and {len(row['addresses'])-5} more")
    print()
    return result


def find_shared_funders(dfs: dict[str, pd.DataFrame],
                        min_eth: float = 0.001) -> pd.DataFrame:
    """
    Find addresses that funded multiple wallets in your dataset.
    Shared funders indicate operator-level control or cluster membership.

    dfs: dict mapping wallet_address → normal_df

    Example:
        find_shared_funders({
            "0xWALLET1": df1,
            "0xWALLET2": df2,
            "0xWALLET3": df3,
        })
    """
    funder_map = defaultdict(set)

    for wallet, df in dfs.items():
        if df.empty:
            continue
        val = "value_eth" if "value_eth" in df.columns else "value_norm"
        inflows = df[
            (df["direction"] == "in") & (df[val] >= min_eth)
        ]
        for _, tx in inflows.iterrows():
            funder_map[tx["from"].lower()].add(wallet.lower())

    rows = []
    for funder, funded in funder_map.items():
        if len(funded) >= 2:
            rows.append({
                "funder":           funder,
                "label":            lookup_label(funder),
                "category":         KNOWN_LABELS.get(funder, {}).get("category"),
                "funded_count":     len(funded),
                "funded_wallets":   list(funded),
            })

    if not rows:
        print("  No shared funders found.")
        return pd.DataFrame()

    result = (pd.DataFrame(rows)
                .sort_values("funded_count", ascending=False)
                .reset_index(drop=True))

    print(f"\n  SHARED FUNDERS ({len(result)} found)")
    print(f"  {'─'*40}")
    for _, row in result.iterrows():
        lbl = row["label"] if row["label"] != row["funder"] else row["funder"][:20]
        print(f"  {lbl}  funded {row['funded_count']} wallets")
    print()
    return result


# ═════════════════════════════════════════════════════════════════
# 8. TOKEN ANALYSIS
# ═════════════════════════════════════════════════════════════════

def token_summary(erc20_df: pd.DataFrame,
                  target: str) -> pd.DataFrame:
    """
    Summarize ERC-20 token activity — which tokens, volumes, directions.
    Use this to identify what assets the wallet is handling.

    Example:
        token_summary(erc20_df, "0xTARGET")
    """
    if erc20_df.empty:
        print("  No ERC-20 data.")
        return pd.DataFrame()

    addr = target.lower()
    rows = []

    for token, group in erc20_df.groupby("tokenSymbol"):
        in_vol  = group[group["direction"] == "in"]["value_norm"].sum()
        out_vol = group[group["direction"] == "out"]["value_norm"].sum()
        rows.append({
            "token":         token,
            "contract":      group["contractAddress"].iloc[0],
            "tx_count":      len(group),
            "volume_in":     in_vol,
            "volume_out":    out_vol,
            "net":           in_vol - out_vol,
            "unique_peers":  pd.concat([group["from"], group["to"]]).nunique(),
        })

    result = (pd.DataFrame(rows)
                .sort_values("tx_count", ascending=False)
                .reset_index(drop=True))

    print(f"\n  TOKEN SUMMARY ({len(result)} tokens)")
    print(f"  {'─'*60}")
    print(f"  {'Token':12s}  {'Tx':>6}  {'In':>14}  {'Out':>14}")
    for _, row in result.head(15).iterrows():
        print(f"  {row['token']:12s}  {row['tx_count']:>6,}  "
              f"{row['volume_in']:>14.2f}  {row['volume_out']:>14.2f}")
    print()
    return result


def find_suspicious_tokens(erc20_df: pd.DataFrame) -> pd.DataFrame:
    """
    Flag tokens with suspicious characteristics:
    - Token name contains homoglyphs or lookalike characters
    - Token received from many senders (airdrop pattern)
    - Token with zero decimal places

    Example:
        find_suspicious_tokens(erc20_df)
    """
    if erc20_df.empty:
        return pd.DataFrame()

    suspicious = []
    homoglyph_chars = set("ꓔꓴꓢꓓСΕТАВСРНОКМ")  # Cyrillic/Lisu lookalikes

    for token, group in erc20_df.groupby("tokenSymbol"):
        flags = []

        # Homoglyph check
        if any(c in homoglyph_chars for c in token):
            flags.append("HOMOGLYPH_TOKEN_SYMBOL")

        name = group["tokenName"].iloc[0] if "tokenName" in group.columns else ""
        if any(c in homoglyph_chars for c in str(name)):
            flags.append("HOMOGLYPH_TOKEN_NAME")

        # Airdrop pattern — received from many unique senders
        senders = group[group["direction"] == "in"]["from"].nunique()
        if senders > 50:
            flags.append(f"MASS_AIRDROP ({senders} senders)")

        # Zero decimal
        if "tokenDecimal" in group.columns:
            if group["tokenDecimal"].iloc[0] == 0:
                flags.append("ZERO_DECIMAL")

        if flags:
            suspicious.append({
                "token":    token,
                "name":     name,
                "contract": group["contractAddress"].iloc[0],
                "flags":    ", ".join(flags),
                "tx_count": len(group),
            })

    result = pd.DataFrame(suspicious)
    if not result.empty:
        print(f"\n  ⚠️  SUSPICIOUS TOKENS ({len(result)} found)")
        for _, row in result.iterrows():
            print(f"    {row['token']:15s}  {row['flags']}")
    else:
        print("  ✅ No suspicious tokens found")
    print()
    return result


# ═════════════════════════════════════════════════════════════════
# 9. GRAPH ANALYSIS
# ═════════════════════════════════════════════════════════════════

def build_flow_graph(normal_df: pd.DataFrame,
                     min_value: float = 0.0,
                     label_nodes: bool = True) -> nx.DiGraph:
    """
    Build a directed transaction graph from a normal transactions DataFrame.
    Nodes = addresses, edges = ETH flows, weights = total ETH transferred.

    Example:
        G = build_flow_graph(normal_df, min_value=0.01)
    """
    G   = nx.DiGraph()
    val = "value_eth" if "value_eth" in normal_df.columns else "value_norm"

    edges = (
        normal_df[normal_df.get("isError", pd.Series(0)) != 1]
        .groupby(["from", "to"])
        .agg(weight=(val, "sum"), tx_count=("hash", "count"))
        .reset_index()
    )
    edges = edges[edges["weight"] >= min_value]

    for _, row in edges.iterrows():
        if row["from"] and row["to"]:
            G.add_edge(row["from"], row["to"],
                       weight=row["weight"],
                       tx_count=row["tx_count"])

    if label_nodes:
        for node in G.nodes():
            info = KNOWN_LABELS.get(node.lower(), {})
            G.nodes[node]["label"]    = info.get("label", "")
            G.nodes[node]["category"] = info.get("category", "unknown")

    print(f"[+] Graph built: {G.number_of_nodes()} nodes, "
          f"{G.number_of_edges()} edges, "
          f"{G.size(weight='weight'):.2f} ETH total")
    return G


def graph_summary(G: nx.DiGraph) -> pd.DataFrame:
    """
    Compute key graph metrics for all nodes.
    Betweenness centrality identifies chokepoints in the flow network.

    Example:
        metrics = graph_summary(G)
        metrics[metrics["is_mixer"] == True]
    """
    if G.number_of_nodes() == 0:
        return pd.DataFrame()

    metrics               = pd.DataFrame(index=list(G.nodes()))
    metrics["label"]      = pd.Series(nx.get_node_attributes(G, "label"))
    metrics["category"]   = pd.Series(nx.get_node_attributes(G, "category"))
    metrics["in_degree"]  = dict(G.in_degree())
    metrics["out_degree"] = dict(G.out_degree())
    metrics["in_weight"]  = dict(G.in_degree(weight="weight"))
    metrics["out_weight"] = dict(G.out_degree(weight="weight"))
    metrics["net_flow"]   = metrics["in_weight"] - metrics["out_weight"]

    if G.number_of_nodes() < 1000:
        metrics["betweenness"] = nx.betweenness_centrality(G, weight="weight")
        metrics["pagerank"]    = nx.pagerank(G, weight="weight")

    metrics["is_cex"]   = metrics["category"] == "cex"
    metrics["is_mixer"] = metrics["category"] == "mixer"
    metrics["is_defi"]  = metrics["category"] == "defi"

    return metrics.sort_values(
        "betweenness" if "betweenness" in metrics.columns else "in_weight",
        ascending=False
    )


def find_paths_between(G: nx.DiGraph,
                       source: str,
                       target: str,
                       cutoff: int = 5) -> list:
    """
    Find all paths between two addresses in the flow graph.
    Use this to prove a connection between two wallets.

    Example:
        paths = find_paths_between(G, "0xSUSPECT", "0xBINANCE")
    """
    try:
        paths = list(nx.all_simple_paths(
            G, source.lower(), target.lower(), cutoff=cutoff
        ))
        if paths:
            print(f"\n  PATHS: {source[:12]}... → {target[:12]}...")
            print(f"  Found {len(paths)} path(s):")
            for i, path in enumerate(paths[:10]):
                labels = [lookup_label(n) for n in path]
                hops   = len(path) - 1
                print(f"    [{i+1}] {hops} hops: "
                      f"{' → '.join([l[:20] for l in labels])}")
        else:
            print(f"  No path found from {source[:12]}... to {target[:12]}...")
        return paths
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        print(f"  No path found.")
        return []


def detect_peel_chain(G: nx.DiGraph,
                      min_length: int = 3) -> list[list]:
    """
    Detect peel chains — linear sequences of wallets where each one
    receives from exactly one address and sends to exactly one address.
    Classic obfuscation technique.

    Example:
        chains = detect_peel_chain(G, min_length=3)
    """
    candidates       = []
    visited_in_chain = set()

    for node in G.nodes():
        if G.in_degree(node) == 1 and G.out_degree(node) == 1:
            candidates.append(node)

    chains = []
    for start in candidates:
        if start in visited_in_chain:
            continue

        # Walk backwards to chain start
        chain_start = start
        while True:
            preds = list(G.predecessors(chain_start))
            if len(preds) != 1:
                break
            pred = preds[0]
            if G.in_degree(pred) != 1 or G.out_degree(pred) != 1:
                break
            chain_start = pred

        # Walk forward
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

    if chains:
        print(f"\n  ⚠️  PEEL CHAINS DETECTED: {len(chains)}")
        for i, chain in enumerate(chains):
            labels = [lookup_label(n) or n[:12] for n in chain]
            print(f"    [{i+1}] Length {len(chain)}: "
                  f"{' → '.join([l[:16] for l in labels])}")
    else:
        print("  ✅ No peel chains detected")
    print()
    return chains


# ═════════════════════════════════════════════════════════════════
# 10. CROSS-CHAIN CORRELATION
# ═════════════════════════════════════════════════════════════════

def compare_chain_activity(reports: dict[str, dict]) -> pd.DataFrame:
    """
    Compare wallet activity across multiple chains side by side.
    Pass a dict of chain_name → investigation report dict.

    Example:
        compare_chain_activity({
            "ethereum": eth_report,
            "arbitrum": arb_report,
            "polygon":  poly_report,
        })
    """
    rows = []
    for chain, report in reports.items():
        vol  = report.get("volume", {})
        iden = report.get("identity", {})
        rows.append({
            "chain":          chain,
            "nonce":          iden.get("nonce", 0),
            "balance":        iden.get("balance_eth", 0),
            "native_in":      vol.get("eth_in", 0),
            "native_out":     vol.get("eth_out", 0),
            "internal_in":    vol.get("internal_eth_in", 0),
            "fees_paid":      vol.get("total_tx_fees_eth", 0),
            "unique_tokens":  vol.get("unique_tokens", 0),
            "first_seen":     vol.get("first_seen"),
            "last_seen":      vol.get("last_seen"),
            "active_days":    vol.get("active_days", 0),
            "risk_flags":     len(report.get("risk_flags", [])),
        })

    result = pd.DataFrame(rows)
    print(f"\n  CROSS-CHAIN COMPARISON")
    print(f"  {'─'*70}")
    print(result.to_string(index=False))
    print()
    return result


def find_timing_overlap(dfs: dict[str, pd.DataFrame],
                        window_hours: int = 24) -> pd.DataFrame:
    """
    Find time windows where the same wallet was active on multiple chains.
    Simultaneous cross-chain activity suggests scripted operation.

    dfs: dict mapping chain_name → normal_df

    Example:
        find_timing_overlap({
            "ethereum": eth_normal_df,
            "arbitrum": arb_normal_df,
        })
    """
    all_events = []
    for chain, df in dfs.items():
        if df.empty:
            continue
        for _, tx in df.iterrows():
            all_events.append({
                "chain":     chain,
                "timeStamp": tx.get("timeStamp"),
                "direction": tx.get("direction"),
                "value":     tx.get("value_eth", 0),
            })

    if not all_events:
        return pd.DataFrame()

    events  = pd.DataFrame(all_events).sort_values("timeStamp")
    window  = pd.Timedelta(hours=window_hours)
    overlaps = []

    for i, row in events.iterrows():
        t      = row["timeStamp"]
        nearby = events[
            (events["timeStamp"] >= t) &
            (events["timeStamp"] <= t + window) &
            (events["chain"] != row["chain"])
        ]
        if not nearby.empty:
            chains_active = set(nearby["chain"].tolist() + [row["chain"]])
            overlaps.append({
                "window_start":  t,
                "chains_active": list(chains_active),
                "chain_count":   len(chains_active),
            })

    if not overlaps:
        print("  No cross-chain timing overlap found.")
        return pd.DataFrame()

    result = (pd.DataFrame(overlaps)
                .drop_duplicates(subset="window_start")
                .sort_values("chain_count", ascending=False)
                .reset_index(drop=True))

    print(f"\n  Cross-chain timing overlaps: {len(result)}")
    return result


# ═════════════════════════════════════════════════════════════════
# 11. REPORT GENERATION
# ═════════════════════════════════════════════════════════════════

def generate_investigation_summary(target: str,
                                   normal_df: pd.DataFrame,
                                   internal_df: pd.DataFrame,
                                   erc20_df: pd.DataFrame,
                                   chain: str = "ethereum") -> str:
    """
    Generate a structured plain-text investigation summary.
    Use this to document findings at the end of an investigation.

    Example:
        summary = generate_investigation_summary(
            "0xTARGET", normal_df, internal_df, erc20_df
        )
        print(summary)
        # Or save it:
        with open("investigation_notes.txt", "w") as f:
            f.write(summary)
    """
    lines  = []
    now    = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    val    = "value_eth" if "value_eth" in normal_df.columns else "value_norm"
    token  = CHAIN_CONFIG.get(chain, {}).get("native_token", "ETH")

    lines.append("═" * 60)
    lines.append("  INVESTIGATION SUMMARY")
    lines.append(f"  Target    : {target}")
    lines.append(f"  Chain     : {chain.upper()}")
    lines.append(f"  Generated : {now}")
    lines.append("═" * 60)

    if not normal_df.empty:
        eth_in   = normal_df[normal_df["direction"] == "in"][val].sum()
        eth_out  = normal_df[normal_df["direction"] == "out"][val].sum()
        first    = normal_df["timeStamp"].min()
        last     = normal_df["timeStamp"].max()
        days     = (last - first).days if pd.notna(first) else 0

        lines.append(f"\n  ACTIVITY")
        lines.append(f"  First seen   : {first}")
        lines.append(f"  Last seen    : {last}")
        lines.append(f"  Active days  : {days:,}")
        lines.append(f"  Transactions : {len(normal_df):,}")
        lines.append(f"\n  VOLUME")
        lines.append(f"  {token} In      : {eth_in:.4f}")
        lines.append(f"  {token} Out     : {eth_out:.4f}")
        lines.append(f"  Passthrough  : {min(eth_in,eth_out)/max(eth_in,eth_out)*100:.1f}%"
                     if max(eth_in, eth_out) > 0 else "  Passthrough  : N/A")

    if not erc20_df.empty:
        lines.append(f"\n  TOKENS")
        lines.append(f"  Unique tokens : {erc20_df['tokenSymbol'].nunique():,}")
        top_tokens = (erc20_df.groupby("tokenSymbol")
                               .size()
                               .sort_values(ascending=False)
                               .head(5))
        for token_sym, count in top_tokens.items():
            lines.append(f"    {token_sym:15s}  {count:,} txs")

    lines.append(f"\n  NOTES")
    lines.append(f"  [Add manual investigation notes here]")
    lines.append("\n" + "═" * 60)

    summary = "\n".join(lines)
    return summary


def export_counterparties(counterparties_df: pd.DataFrame,
                          output_path: str = "counterparties_labeled.csv") -> None:
    """
    Export counterparties DataFrame with labels to CSV.
    Use this to share findings or import into other tools.

    Example:
        export_counterparties(report["counterparties"], "case_001_counterparties.csv")
    """
    df = counterparties_df.copy()

    # Ensure label column exists
    if "address_label" not in df.columns:
        df["address_label"] = df["address"].str.lower().map(
            lambda a: KNOWN_LABELS.get(a, {}).get("label")
        )

    df.to_csv(output_path, index=False)
    print(f"[+] Exported {len(df):,} counterparties to: {output_path}")


# ═════════════════════════════════════════════════════════════════
# 12. QUICK INVESTIGATION LAUNCHER
# ═════════════════════════════════════════════════════════════════

def quick_investigate(target: str,
                      chain: str = "ethereum",
                      start_block: int = 0) -> dict:
    """
    One-line full investigation launcher.
    Wraps WalletInvestigator, prints report, and returns report dict.

    Example:
        report = quick_investigate("0xTARGET", chain="arbitrum")
        # Then use report["counterparties"], report["raw_data"], etc.
    """
    from wallet_investigator import WalletInvestigator
    inv    = WalletInvestigator(chain=chain)
    report = inv.investigate(target, start_block=start_block)
    inv.print_report(report)
    return report


def quick_trace(target: str,
                direction: str = "backward",
                max_depth: int = 3,
                min_eth: float = 0.001,
                chain: str = "ethereum") -> dict:
    """
    One-line multi-hop trace launcher.

    Example:
        result = quick_trace("0xTARGET", direction="backward", max_depth=3)
        result = quick_trace("0xTARGET", direction="forward",  max_depth=2, min_eth=0.01)
    """
    from multi_hop_tracer import MultiHopTracer
    tracer = MultiHopTracer(chain=chain)
    result = tracer.trace(
        seed_address=target,
        direction=direction,
        max_depth=max_depth,
        min_eth=min_eth,
    )
    tracer.print_trace(result)
    return result


def run_full_analysis(target: str,
                      chain: str = "ethereum",
                      trace_direction: str = "backward",
                      trace_depth: int = 3,
                      min_eth: float = 0.001) -> dict:
    """
    Run the complete investigation pipeline in one call:
        1. Full wallet investigation
        2. Multi-hop trace
        3. Flow summary
        4. Mixer scan
        5. Burst detection
        6. Vanity prefix check
        7. Token summary

    Example:
        results = run_full_analysis("0xTARGET", chain="ethereum")
    """
    print(f"\n{'█'*60}")
    print(f"  FULL ANALYSIS PIPELINE")
    print(f"  Target : {target}")
    print(f"  Chain  : {chain.upper()}")
    print(f"{'█'*60}")

    # Step 1 — Wallet investigation
    print("\n[1/5] Running wallet investigation...")
    report    = quick_investigate(target, chain=chain)
    normal    = report["raw_data"]["normal"]
    internal  = report["raw_data"]["internal"]
    erc20     = report["raw_data"]["erc20"]

    # Step 2 — Flow summary
    print("\n[2/5] Flow analysis...")
    flow = flow_summary(normal, target)

    # Step 3 — Mixer scan
    print("\n[3/5] Mixer scan...")
    mixers = find_mixer_interactions(normal, internal)

    # Step 4 — Burst detection
    print("\n[4/5] Burst detection...")
    bursts = find_burst_windows(normal, threshold=8)
    if not bursts.empty:
        print(f"  ⚠️  {len(bursts)} burst windows found")
        print(bursts.head(3).to_string(index=False))

    # Step 5 — Token analysis
    print("\n[5/5] Token analysis...")
    if not erc20.empty:
        token_summary(erc20, target)
        find_suspicious_tokens(erc20)

    # Vanity check on all counterparties
    if not report["counterparties"].empty:
        addrs = report["counterparties"]["address"].tolist()
        print("\n  Vanity cluster check...")
        find_vanity_clusters(addrs)

    # Summary
    summary = generate_investigation_summary(
        target, normal, internal, erc20, chain=chain
    )

    return {
        "report":   report,
        "flow":     flow,
        "mixers":   mixers,
        "bursts":   bursts,
        "summary":  summary,
    }


# ═════════════════════════════════════════════════════════════════
# QUICK REFERENCE — print all available functions
# ═════════════════════════════════════════════════════════════════

def help():
    """Print all available toolkit functions with one-line descriptions."""
    functions = {
        "ADDRESS VALIDATION": {
            "is_valid_address(addr)":               "Check if address format is valid",
            "checksum(addr)":                       "Return EIP-55 checksummed address",
            "check_address(addr)":                  "Full address classifier with label lookup",
            "batch_check_addresses(addrs)":         "Check a list of addresses against KNOWN_LABELS",
            "lookup_label(addr)":                   "Fast label lookup — returns label or address",
            "lookup_selector(selector)":            "Decode 4-byte function selector",
            "find_unknown_addresses(df)":           "Find all addresses not in KNOWN_LABELS",
        },
        "LABEL ENRICHMENT": {
            "enrich_addresses(df, cols)":           "Add label/category columns to any DataFrame",
            "add_label(addr, label, category)":     "Add new address to KNOWN_LABELS at runtime",
            "label_summary()":                      "Print summary of all known labels by category",
        },
        "DATA AUDITING": {
            "audit_dataframe(df, name)":            "Validate DataFrame for data quality issues",
            "load_investigation(folder)":           "Load all CSVs from a wallet_investigator run",
        },
        "FLOW ANALYSIS": {
            "flow_summary(df, target)":             "Complete ETH in/out/fees/passthrough summary",
            "net_flow_by_address(df, target)":      "Net flow per counterparty",
            "trace_specific_flow(df, from, to)":    "Extract all txs between two addresses",
            "large_transactions(df, top_n)":        "Return top N transactions by value",
        },
        "COUNTERPARTY ANALYSIS": {
            "classify_counterparties(df, target)":  "Classify counterparties by known category",
            "find_mixer_interactions(normal, int)": "Scan for mixer interactions in all tx types",
            "bidirectional_relationships(df, t)":   "Find addresses with 2-way flows",
        },
        "TEMPORAL ANALYSIS": {
            "activity_timeline(df, freq)":          "Aggregate activity by time period",
            "detect_coordinated_timing(dfs)":       "Check if multiple wallets act in same window",
            "transaction_velocity(df)":             "Compute tx speed metrics, detect automation",
            "find_burst_windows(df, window, thresh)":"Find time windows with high tx density",
        },
        "CLUSTER DETECTION": {
            "detect_vanity_prefix(addr)":           "Check if address has a vanity prefix",
            "find_vanity_clusters(addrs)":          "Group addresses by shared prefix",
            "find_shared_funders(dfs)":             "Find addresses funding multiple wallets",
        },
        "TOKEN ANALYSIS": {
            "token_summary(erc20_df, target)":      "Summarize ERC-20 activity by token",
            "find_suspicious_tokens(erc20_df)":     "Flag tokens with homoglyphs or airdrop patterns",
        },
        "GRAPH ANALYSIS": {
            "build_flow_graph(df, min_value)":      "Build directed transaction graph",
            "graph_summary(G)":                     "Compute betweenness, pagerank, flow metrics",
            "find_paths_between(G, src, tgt)":      "Find all paths between two addresses",
            "detect_peel_chain(G)":                 "Detect linear obfuscation chains",
        },
        "CROSS-CHAIN": {
            "compare_chain_activity(reports)":      "Compare wallet activity across chains",
            "find_timing_overlap(dfs)":             "Find simultaneous cross-chain activity",
        },
        "REPORTING": {
            "generate_investigation_summary(...)":  "Generate plain-text investigation summary",
            "export_counterparties(df, path)":      "Export labeled counterparties to CSV",
        },
        "LAUNCHERS": {
            "quick_investigate(target, chain)":     "One-line full wallet investigation",
            "quick_trace(target, direction)":       "One-line multi-hop trace",
            "run_full_analysis(target, chain)":     "Complete pipeline — investigate + trace + analyze",
        },
    }

    print(f"\n{'═'*65}")
    print(f"  INVESTIGATION TOOLKIT — QUICK REFERENCE")
    print(f"{'═'*65}")
    for section, funcs in functions.items():
        print(f"\n  {section}")
        print(f"  {'─'*60}")
        for fn, desc in funcs.items():
            print(f"  {fn:45s}  {desc}")
    print(f"\n{'═'*65}\n")
