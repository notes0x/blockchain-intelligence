"""Deterministic evidence bundles and claim-to-source validation for signals."""

import json
import hashlib
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[$€£]\s*)?"
    r"(\d[\d,]*(?:\.\d+)?)\s*([KMB])?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_THREAD_PREFIX_RE = re.compile(r"(?m)^\s*[12]/2:\s*")
_SENTENCE_SPLIT_RE = re.compile(r"(?<!\d)[.!?](?:[\"')\]]*)\s+(?=[A-Z0-9])")
_MULTIPLIERS = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported report JSON value: {type(value).__name__}")


def signal_evidence_digest(evidence):
    serialized = json.dumps(
        evidence, sort_keys=True, separators=(",", ":"), default=_json_default
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, dict):
        return " ".join(_text(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return " ".join(_text(item) for item in value)
    return str(value)


def numeric_claims(text):
    text = _URL_RE.sub("", _THREAD_PREFIX_RE.sub("", str(text)))
    result = []
    for match in _NUMBER_RE.finditer(text):
        try:
            value = Decimal(match.group(1).replace(",", ""))
        except InvalidOperation:
            continue
        result.append((
            value * _MULTIPLIERS[(match.group(2) or "").upper()],
            match.group(0).strip(),
        ))
    return result


def split_claims(draft):
    text = _THREAD_PREFIX_RE.sub("", str(draft or "").strip())
    if not text:
        return []
    return [
        claim.strip()
        for line in text.splitlines()
        for claim in _SENTENCE_SPLIT_RE.split(line)
        if claim.strip()
    ]


def build_signal_report(signal):
    """Build a deterministic report whose facts all identify their source."""
    raw_context = signal.get("context_json")
    if isinstance(raw_context, str):
        try:
            context = json.loads(raw_context)
        except (TypeError, ValueError) as exc:
            raise ValueError("Stored signal context_json is malformed") from exc
    else:
        context = raw_context
    if context is not None and not isinstance(context, dict):
        raise ValueError("Stored signal context_json must be a JSON object")
    context_available = isinstance(context, dict) and bool(context)
    context = context or {}

    chain = str(signal.get("chain") or "ethereum").lower()
    explorer = {
        "ethereum": "https://etherscan.io",
        "arbitrum": "https://arbiscan.io",
        "polygon": "https://polygonscan.com",
        "optimism": "https://optimistic.etherscan.io",
        "base": "https://basescan.org",
        "avalanche": "https://snowtrace.io",
    }.get(chain)
    tx_hash = signal.get("tx_hash")
    tx_url = f"{explorer}/tx/{tx_hash}" if explorer and tx_hash else None
    evidence = []

    def add(evidence_id, label, value, source, source_ref=None, source_status="recorded"):
        if value is None or value == "":
            return
        evidence.append({
            "id": evidence_id,
            "label": label,
            "value": value,
            "source": source,
            "source_ref": source_ref,
            "source_status": source_status,
        })

    add("E-TX", "Transaction hash", tx_hash, "signal_events.tx_hash", tx_url)
    add(
        "E-TIME", "Block time", signal.get("block_time"),
        "signal_events.block_time", tx_url,
    )
    add("E-FROM", "From address", signal.get("from_address"), "signal_events.from_address", tx_url)
    add("E-TO", "To address", signal.get("to_address"), "signal_events.to_address", tx_url)
    add("E-FROM-LABEL", "From entity label", signal.get("from_entity_name"), "signal_events.from_entity_name", tx_url)
    add("E-TO-LABEL", "To entity label", signal.get("to_entity_name"), "signal_events.to_entity_name", tx_url)
    add("E-ASSET", "Token symbol", signal.get("token_symbol"), "signal_events.token_symbol", tx_url)
    add("E-AMOUNT", "Token amount", signal.get("amount"), "signal_events.amount", tx_url)
    add("E-USD", "Recorded USD estimate", signal.get("amount_usd"), "signal_events.amount_usd", tx_url, "estimate")
    add("E-PATTERN", "Detected pattern", signal.get("pattern_type"), "signal_events.pattern_type")
    add("E-SCORE", "Rule-based score", signal.get("score"), "signal_events.score")

    for index, factor in enumerate(context.get("score_factors") or [], 1):
        add(f"E-SCORE-FACTOR-{index}", "Scoring factor", factor, "signal_events.context_json.score_factors")

    analyst_notes = context.get("analyst_notes")
    if analyst_notes:
        add(
            "E-ANALYST-NOTES", "Analyst-provided notes", analyst_notes,
            "analyst input", source_status="unverified_analyst_input",
        )

    limitations = [
        "This report reflects stored signal data; it does not independently verify provider completeness.",
        "USD amounts are estimates as stored with the signal.",
        "Analyst notes are unverified input and are not treated as independently verified evidence.",
        "Rule-based scores and detected patterns are system outputs, not proof of intent or misconduct.",
    ]
    if not context_available:
        limitations.append("Structured context_json is unavailable; the report uses only populated signal columns.")

    return {
        "report_type": "signal_evidence_report",
        "signal_id": signal.get("id"),
        "chain": chain,
        "generated_from": "signal_events and stored context_json",
        "source_context_status": "available" if context_available else "unavailable",
        "summary": {
            "pattern": signal.get("pattern_type"),
            "from": signal.get("from_entity_name") or signal.get("from_address"),
            "to": signal.get("to_entity_name") or signal.get("to_address"),
            "amount": signal.get("amount"),
            "token": signal.get("token_symbol"),
            "amount_usd": signal.get("amount_usd"),
            "block_time": signal.get("block_time"),
            "transaction_url": tx_url,
        },
        "evidence": evidence,
        "limitations": limitations,
    }


def validate_claim_evidence(draft, evidence, claim_evidence, analyst_reviewed=False):
    """Require each sentence to cite evidence and every number to match cited values."""
    claims = split_claims(draft)
    if not claims:
        return {"status": "failed", "reason": "Draft is empty.", "claims": []}

    evidence_by_id = {item["id"]: item for item in evidence}
    if not isinstance(claim_evidence, list) or len(claim_evidence) != len(claims):
        return {
            "status": "unverified",
            "reason": "Each draft sentence needs an evidence selection.",
            "claims": [{"text": claim, "evidence_ids": []} for claim in claims],
        }

    checked = []
    errors = []
    for index, claim in enumerate(claims):
        selected = claim_evidence[index]
        if isinstance(selected, dict):
            if selected.get("text") != claim:
                errors.append(f"Sentence {index + 1} changed after its evidence was selected.")
            selected = selected.get("evidence_ids")
        evidence_ids = sorted(set(selected)) if isinstance(selected, list) else []
        invalid_ids = [item for item in evidence_ids if item not in evidence_by_id]
        if invalid_ids:
            errors.append(f"Sentence {index + 1} cites unknown evidence.")
            evidence_ids = [item for item in evidence_ids if item in evidence_by_id]
        if not evidence_ids:
            errors.append(f"Sentence {index + 1} has no evidence citation.")

        supported_numbers = {
            value
            for evidence_id in evidence_ids
            for value, _raw in numeric_claims(_text(evidence_by_id[evidence_id]["value"]))
        }
        for value, raw in numeric_claims(claim):
            if value not in supported_numbers:
                errors.append(f"Sentence {index + 1} numeric claim {raw!r} is not supported by its cited evidence.")
        checked.append({"text": claim, "evidence_ids": evidence_ids})

    if not analyst_reviewed:
        errors.append("Analyst must attest that the wording and attribution were reviewed against the cited evidence.")

    if errors:
        return {"status": "failed", "reason": " ".join(errors), "claims": checked}
    return {
        "status": "passed",
        "reason": "All sentences cite known evidence, numeric claims match cited values, and an analyst attested to the wording.",
        "claims": checked,
        "scope": "Evidence links and numbers are checked mechanically; semantic truth is analyst-attested, not automatically proven.",
    }
