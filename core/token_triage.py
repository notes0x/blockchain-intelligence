"""Exact, contract-keyed ERC-20 transfer triage helpers."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import requests


logger = logging.getLogger(__name__)


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _timestamp_key(value: Any) -> tuple[float, str] | None:
    if value is None:
        return None
    try:
        timestamp = float(value.timestamp())
        return timestamp, value.isoformat()
    except (AttributeError, TypeError, ValueError, OverflowError):
        pass
    try:
        timestamp = float(value)
        return timestamp, str(value)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp(), parsed.isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _valid_price(price_state: dict[str, Any] | None) -> Decimal | None:
    if not price_state or price_state.get("status") != "available":
        return None
    try:
        price = Decimal(str(price_state.get("price_usd")))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return price if price.is_finite() and price >= 0 else None


def _metadata_risk(symbol: Any, name: Any) -> str | None:
    symbol = symbol if isinstance(symbol, str) else ""
    name = name if isinstance(name, str) else ""
    if symbol and not symbol.isascii():
        return "non_ascii_symbol"
    text = f"{symbol} {name}".lower()
    if any(marker in text for marker in ("http", "www.", ".com", ".org", ".net")):
        return "url_like_metadata"
    if symbol.strip().lower() in {
        "token", "coin", "airdrop", "reward", "free", "erc20", "erc-20"
    }:
        return "generic_symbol"
    return None


def build_token_positions(
    transfers,
    *,
    prices: dict[tuple[str, str], dict[str, Any]],
    notable_addresses: set[str],
    min_candidate_usd: Decimal = Decimal("100"),
) -> list[dict[str, Any]]:
    """Build scoped per-wallet/per-contract positions without trusting tickers."""
    if transfers is None or transfers.empty:
        return []

    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in transfers.to_dict("records"):
        chain = str(row.get("chain") or "ethereum").lower()
        wallet = str(row.get("hop_address") or row.get("source_address") or "").lower()
        contract = str(row.get("contractAddress") or "").lower()
        if not wallet or not contract:
            continue
        groups.setdefault((chain, wallet, contract), []).append(row)

    output = []
    notable = {address.lower() for address in notable_addresses}
    for (chain, wallet, contract), rows in sorted(groups.items()):
        contract_valid = re.fullmatch(r"0x[0-9a-f]{40}", contract) is not None
        decimals = {
            int(row["tokenDecimal"])
            for row in rows
            if row.get("tokenDecimal") is not None
            and str(row.get("tokenDecimal")).isdigit()
            and 0 <= int(row["tokenDecimal"]) <= 255
        }
        decimals_valid = (
            len(decimals) == 1
            and all(row.get("tokenDecimal_status", "valid") == "valid" for row in rows)
        )
        metadata_risk = next(
            (
                risk for row in rows
                if (risk := _metadata_risk(
                    row.get("tokenSymbol"), row.get("tokenName")
                )) is not None
            ),
            None,
        )
        price_state = prices.get((chain, contract), {"status": "unpriced"})
        price = _valid_price(price_state)

        incoming_raw = 0
        outgoing_raw = 0
        raw_values_valid = decimals_valid and contract_valid
        for row in rows:
            raw_value = row.get("value_raw")
            if row.get("value_raw_status", "valid") != "valid":
                raw_values_valid = False
                continue
            try:
                value = int(str(raw_value))
                if value < 0 or value >= 2**256:
                    raise ValueError
            except (TypeError, ValueError):
                raw_values_valid = False
                continue
            if row.get("direction") == "in":
                incoming_raw += value
            elif row.get("direction") == "out":
                outgoing_raw += value
            else:
                raw_values_valid = False

        net_raw = incoming_raw - outgoing_raw
        if raw_values_valid:
            scale = Decimal(10) ** next(iter(decimals))
            incoming_units = Decimal(incoming_raw) / scale
            outgoing_units = Decimal(outgoing_raw) / scale
            net_units = Decimal(net_raw) / scale
            gross_units = incoming_units + outgoing_units
        else:
            incoming_units = outgoing_units = net_units = gross_units = None

        gross_flow_usd = gross_units * price if gross_units is not None and price is not None else None
        net_position_usd = net_units * price if net_units is not None and price is not None else None
        gross_is_material = (
            gross_flow_usd is not None and gross_flow_usd >= min_candidate_usd
        )
        net_is_material = (
            net_position_usd is not None
            and abs(net_position_usd) >= min_candidate_usd
        )

        counterparties = set()
        notable_counterparties = set()
        observed_times = sorted(
            (parsed for row in rows if (parsed := _timestamp_key(row.get("timeStamp")))),
            key=lambda item: item[0],
        )
        for row in rows:
            sender = str(row.get("from") or "").lower()
            recipient = str(row.get("to") or "").lower()
            other = recipient if row.get("direction") == "out" else sender
            if other and other != wallet:
                counterparties.add(other)
                if other in notable:
                    notable_counterparties.add(other)

        reasons = []
        if gross_is_material:
            reasons.append("material_flow_value")
        if net_is_material:
            reasons.append("material_net_position_estimate")
        if notable_counterparties:
            reasons.append("notable_counterparty")
        if metadata_risk:
            reasons.append("suspicious_metadata_review")
        if not contract_valid:
            reasons.append("invalid_contract_review")
        if not decimals_valid:
            reasons.append("invalid_decimals_review")
        if not raw_values_valid:
            reasons.append("invalid_raw_amount_review")
        if price is None:
            reasons.append("price_unavailable_review")
        candidate = bool(reasons)
        if not candidate:
            reasons.append("no_candidate_trigger")
        balance_query_eligible = bool(
            contract_valid and (gross_is_material or net_is_material)
        )
        output.append({
            "chain": chain,
            "wallet_address": wallet,
            "contract_address": contract,
            "contract_status": "valid" if contract_valid else "invalid",
            "token_symbol": next((r.get("tokenSymbol") for r in rows if r.get("tokenSymbol")), None),
            "token_name": next((r.get("tokenName") for r in rows if r.get("tokenName")), None),
            "token_decimals": next(iter(decimals)) if decimals_valid else None,
            "decimals_status": "valid" if decimals_valid else "invalid_or_inconsistent",
            "incoming_raw": str(incoming_raw) if raw_values_valid else None,
            "outgoing_raw": str(outgoing_raw) if raw_values_valid else None,
            "net_raw": str(net_raw) if raw_values_valid else None,
            "incoming_units": _decimal_text(incoming_units),
            "outgoing_units": _decimal_text(outgoing_units),
            "net_units": _decimal_text(net_units),
            "gross_flow_units": _decimal_text(gross_units),
            "transfer_count": len(rows),
            "event_ids": sorted(str(r.get("event_id", "")) for r in rows),
            "first_seen": observed_times[0][1] if observed_times else None,
            "last_seen": observed_times[-1][1] if observed_times else None,
            "counterparties": sorted(counterparties),
            "notable_counterparties": sorted(notable_counterparties),
            "metadata_risk": metadata_risk,
            "price_usd": _decimal_text(price),
            "last_known_price_usd": (
                price_state.get("price_usd")
                if price_state.get("status") == "stale" else None
            ),
            "price_status": price_state.get("status", "unpriced"),
            "price_source": price_state.get("source"),
            "price_retrieved_at": price_state.get("retrieved_at"),
            "valuation_basis": "current price applied to fetched-range gross/net units",
            "gross_flow_usd": _decimal_text(gross_flow_usd),
            "net_position_usd_estimate": _decimal_text(net_position_usd),
            "net_scope": "transfer-derived estimate over fetched block range; not an authoritative current balance",
            "candidate": candidate,
            "candidate_status": (
                "value_candidate"
                if gross_is_material or net_is_material
                else "review_only" if candidate else "not_candidate"
            ),
            "candidate_reasons": reasons,
            "balance_query_eligible": balance_query_eligible,
            "balance_query_status": "pending" if balance_query_eligible else "not_eligible",
            "trace_expansion_eligible": bool(
                contract_valid and (gross_is_material or net_is_material)
            ),
        })
    return output


def rank_balance_candidates(
    positions: list[dict[str, Any]],
    *,
    max_queries: int,
    supported_chains: set[str] | None = None,
) -> list[dict[str, Any]]:
    if max_queries < 0:
        raise ValueError("max_queries cannot be negative")
    eligible = [
        p for p in positions
        if p.get("balance_query_eligible")
        and (
            supported_chains is None
            or str(p.get("chain", "")).lower() in supported_chains
        )
    ]
    eligible.sort(
        key=lambda p: (
            Decimal(str(p.get("gross_flow_usd") or "0")),
            abs(Decimal(str(p.get("net_position_usd_estimate") or "0"))),
        ),
        reverse=True,
    )
    selected = {
        (p["chain"], p["wallet_address"], p["contract_address"])
        for p in eligible[:max_queries]
    }
    result = []
    for position in eligible:
        item = dict(position)
        key = (item["chain"], item["wallet_address"], item["contract_address"])
        if key in selected:
            item["balance_query_status"] = "selected"
        else:
            item["balance_query_status"] = "deferred_budget"
        result.append(item)
    for position in positions:
        if not position.get("balance_query_eligible"):
            result.append({**position, "balance_query_status": "not_eligible"})
        elif (
            supported_chains is not None
            and str(position.get("chain", "")).lower() not in supported_chains
        ):
            result.append({**position, "balance_query_status": "unsupported_chain"})
    return result


class BatchTokenPriceOracle:
    """DefiLlama current token prices, batched and cached by chain/contract."""

    URL = "https://coins.llama.fi/prices/current/{coins}"
    CACHE_FILE = Path(__file__).resolve().parents[1] / "_cache" / "token_triage_prices.json"
    CACHE_TTL = timedelta(minutes=15)
    CHAIN_PREFIXES = {"ethereum": "ethereum", "arbitrum": "arbitrum", "polygon": "polygon"}

    def __init__(self, cache_path: str | os.PathLike | None = None):
        self.cache_path = Path(cache_path) if cache_path else self.CACHE_FILE
        self.cache: dict[str, dict[str, Any]] = {}
        try:
            if self.cache_path.exists():
                loaded = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.cache = loaded
                else:
                    logger.warning("Ignoring malformed token price cache at %s", self.cache_path)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not load token price cache %s: %s", self.cache_path, exc)

    @staticmethod
    def _cache_key(chain: str, contract: str) -> str:
        return f"{chain.lower()}:{contract.lower()}"

    def get_prices(
        self,
        chain: str,
        contracts: list[str],
        *,
        now: datetime | None = None,
    ) -> dict[tuple[str, str], dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        chain = chain.lower()
        prefix = self.CHAIN_PREFIXES.get(chain)
        normalized = sorted({str(c).lower() for c in contracts})
        if not prefix:
            return {
                (chain, contract): {
                    "status": "failed",
                    "error": f"No price-provider chain mapping for {chain}.",
                }
                for contract in normalized
            }

        result = {}
        missing = []
        stale_cache = {}
        for contract in normalized:
            if re.fullmatch(r"0x[0-9a-f]{40}", contract) is None:
                result[(chain, contract)] = {
                    "status": "failed",
                    "error": "Invalid token contract address.",
                }
                continue
            key = self._cache_key(chain, contract)
            cached = self.cache.get(key)
            try:
                retrieved = datetime.fromisoformat(cached["retrieved_at"]) if cached else None
            except (KeyError, TypeError, ValueError):
                retrieved = None
            if cached and retrieved and now - retrieved < self.CACHE_TTL:
                result[(chain, contract)] = dict(cached)
            else:
                if cached and retrieved:
                    stale_cache[contract] = dict(cached)
                missing.append(contract)

        for offset in range(0, len(missing), 100):
            batch = missing[offset:offset + 100]
            coins = ",".join(f"{prefix}:{contract}" for contract in batch)
            retrieved_at = now.isoformat()
            try:
                response = requests.get(self.URL.format(coins=coins), timeout=15)
                response.raise_for_status()
                payload = response.json()
                coin_data = payload.get("coins") if isinstance(payload, dict) else None
                if not isinstance(coin_data, dict):
                    raise ValueError("Price response is missing a coins object.")
                for contract in batch:
                    coin_id = f"{prefix}:{contract}"
                    entry = coin_data.get(coin_id)
                    if isinstance(entry, dict) and entry.get("price") is not None:
                        price = Decimal(str(entry["price"]))
                        if not price.is_finite() or price < 0:
                            result[(chain, contract)] = {
                                "status": "failed",
                                "error": "Price provider returned an invalid price.",
                                "retrieved_at": retrieved_at,
                            }
                            continue
                        state = {
                            "status": "available",
                            "price_usd": format(price, "f"),
                            "timestamp": entry.get("timestamp"),
                            "source": "DefiLlama prices/current",
                            "retrieved_at": retrieved_at,
                        }
                    else:
                        state = {
                            "status": "unpriced",
                            "source": "DefiLlama prices/current",
                            "retrieved_at": retrieved_at,
                        }
                    self.cache[self._cache_key(chain, contract)] = state
                    result[(chain, contract)] = state
            except (requests.RequestException, ValueError, TypeError) as exc:
                logger.warning("Token price batch failed for %s: %s", chain, exc)
                for contract in batch:
                    stale = stale_cache.get(contract)
                    if stale and stale.get("status") == "available":
                        result[(chain, contract)] = {
                            **stale,
                            "status": "stale",
                            "refresh_error": str(exc),
                        }
                    else:
                        result[(chain, contract)] = {
                            "status": "failed",
                            "error": str(exc),
                            "source": "DefiLlama prices/current",
                            "retrieved_at": retrieved_at,
                        }

        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps(self.cache, indent=2, sort_keys=True),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Could not persist token price cache %s: %s", self.cache_path, exc)
        return result


class TokenBalanceCache:
    """Short-lived cache for exact tokenbalance reads keyed by scope and tag."""

    CACHE_FILE = Path(__file__).resolve().parents[1] / "_cache" / "token_triage_balances.json"
    CACHE_TTL = timedelta(minutes=5)
    DAILY_QUERY_LIMIT = 1000

    def __init__(self, cache_path: str | os.PathLike | None = None):
        self.cache_path = Path(cache_path) if cache_path else self.CACHE_FILE
        self.cache: dict[str, dict[str, Any]] = {}
        self.daily_calls: dict[str, int] = {}
        try:
            if self.cache_path.exists():
                loaded = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    if "entries" in loaded or "daily_calls" in loaded:
                        self.cache = loaded.get("entries", {})
                        self.daily_calls = loaded.get("daily_calls", {})
                    else:
                        self.cache = loaded
                else:
                    logger.warning("Ignoring malformed token balance cache at %s", self.cache_path)
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not load token balance cache %s: %s", self.cache_path, exc)

    def _persist(self) -> bool:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps(
                    {"entries": self.cache, "daily_calls": self.daily_calls},
                    indent=2,
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            return True
        except OSError as exc:
            logger.warning("Could not persist token balance cache %s: %s", self.cache_path, exc)
            return False

    def reserve_daily_call(
        self,
        *,
        limit: int = DAILY_QUERY_LIMIT,
        now: datetime | None = None,
    ) -> bool:
        if limit < 0:
            raise ValueError("daily token balance query limit cannot be negative")
        now = now or datetime.now(timezone.utc)
        day = now.date().isoformat()
        used = int(self.daily_calls.get(day, 0))
        if used >= limit:
            return False
        self.daily_calls[day] = used + 1
        if not self._persist():
            self.daily_calls[day] = used
            return False
        return True

    @staticmethod
    def _key(chain: str, address: str, contract: str, block_tag: str) -> str:
        return ":".join(
            (chain.lower(), address.lower(), contract.lower(), block_tag.lower())
        )

    def get(self, chain: str, address: str, contract: str, block_tag: str = "latest",
            *, now: datetime | None = None) -> dict[str, Any] | None:
        now = now or datetime.now(timezone.utc)
        entry = self.cache.get(self._key(chain, address, contract, block_tag))
        if not entry or entry.get("status") != "available":
            return None
        try:
            retrieved = datetime.fromisoformat(entry["retrieved_at"])
        except (KeyError, TypeError, ValueError):
            return None
        return dict(entry) if now - retrieved < self.CACHE_TTL else None

    def put(self, chain: str, address: str, contract: str, state: dict[str, Any],
            block_tag: str = "latest") -> None:
        if state.get("status") != "available":
            return
        self.cache[self._key(chain, address, contract, block_tag)] = dict(state)
        self._persist()


def query_candidate_balances(
    positions: list[dict[str, Any]],
    *,
    client,
    cache: TokenBalanceCache,
    max_queries: int,
    max_daily_queries: int = TokenBalanceCache.DAILY_QUERY_LIMIT,
    supported_chains: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Read tokenbalance only for ranked eligible contracts, sharing client rate limits."""
    ranked = rank_balance_candidates(
        positions, max_queries=max_queries, supported_chains=supported_chains
    )
    counts = {
        "queried": 0,
        "cached": 0,
        "skipped": 0,
        "deferred": 0,
        "deferred_daily_budget": 0,
        "failed": 0,
        "unsupported_chain": 0,
    }
    output = []
    for position in ranked:
        item = dict(position)
        if item["balance_query_status"] == "unsupported_chain":
            item["balance_error"] = (
                f"Etherscan tokenbalance is not enabled for {item['chain']}."
            )
            counts["unsupported_chain"] += 1
            output.append(item)
            continue
        if not item.get("balance_query_eligible"):
            item["balance_query_status"] = "not_eligible"
            counts["skipped"] += 1
            output.append(item)
            continue

        cached = cache.get(
            item["chain"],
            item["wallet_address"],
            item["contract_address"],
            "latest",
        )
        if cached is not None:
            state = cached
            item["balance_query_status"] = "cached"
            counts["cached"] += 1
        elif item["balance_query_status"] == "selected":
            if not cache.reserve_daily_call(limit=max_daily_queries):
                item["balance_query_status"] = "deferred_daily_budget"
                item["balance_error"] = (
                    "Daily tokenbalance query budget is unavailable or exhausted."
                )
                counts["deferred_daily_budget"] += 1
                output.append(item)
                continue
            try:
                state = client.get_token_balance_with_state(
                    item["wallet_address"],
                    item["contract_address"],
                    tag="latest",
                )
            except (ConnectionError, RuntimeError, requests.RequestException) as exc:
                state = {
                    "status": "failed",
                    "balance_raw": None,
                    "error": str(exc),
                    "source": "etherscan:account/tokenbalance",
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "tag": "latest",
                }
            if state.get("status") == "available":
                cache.put(
                    item["chain"],
                    item["wallet_address"],
                    item["contract_address"],
                    state,
                    "latest",
                )
                item["balance_query_status"] = "queried"
                counts["queried"] += 1
            else:
                item["balance_query_status"] = "failed"
                counts["failed"] += 1
        else:
            item["balance_query_status"] = "deferred_budget"
            counts["deferred"] += 1
            output.append(item)
            continue

        item["balance_status"] = state.get("status")
        item["balance_raw"] = state.get("balance_raw")
        item["balance_error"] = state.get("error")
        item["balance_source"] = state.get("source")
        item["balance_retrieved_at"] = state.get("retrieved_at")
        item["balance_snapshot_tag"] = state.get("tag", "latest")
        decimals = item.get("token_decimals")
        if state.get("status") == "available" and decimals is not None:
            item["balance_units"] = _decimal_text(
                Decimal(state["balance_raw"]) / (Decimal(10) ** int(decimals))
            )
            net_raw = item.get("net_raw")
            item["balance_vs_net_delta_raw"] = (
                str(int(state["balance_raw"]) - int(net_raw))
                if net_raw is not None else None
            )
        else:
            item["balance_units"] = None
            item["balance_vs_net_delta_raw"] = None
        output.append(item)
    counts["selected"] = counts["queried"] + counts["cached"]
    counts["candidate_count"] = sum(bool(p.get("candidate")) for p in positions)
    counts["balance_eligible_count"] = sum(
        bool(p.get("balance_query_eligible")) for p in positions
    )
    counts["daily_query_limit"] = max_daily_queries
    return output, counts
