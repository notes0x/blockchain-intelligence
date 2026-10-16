import pytest

from core.reporting import (
    build_signal_report,
    numeric_claims,
    signal_evidence_digest,
    split_claims,
    validate_claim_evidence,
)


def _signal(**overrides):
    signal = {
        "id": 7,
        "chain": "arbitrum",
        "pattern_type": "cex_withdrawal_hold",
        "tx_hash": "0xabc",
        "block_time": "2026-10-16T12:00:00Z",
        "from_address": "0xfrom",
        "to_address": "0xto",
        "from_entity_name": "Exchange A",
        "to_entity_name": "Wallet B",
        "token_symbol": "ETH",
        "amount": 10,
        "amount_usd": 2500000,
        "score": 80,
        "context_json": {"score_factors": ["high-value transfer"]},
    }
    signal.update(overrides)
    return signal


def test_report_contains_stable_evidence_ids_and_chain_aware_tx_link():
    report = build_signal_report(_signal())
    evidence = {item["id"]: item for item in report["evidence"]}

    assert report["chain"] == "arbitrum"
    assert report["summary"]["transaction_url"] == "https://arbiscan.io/tx/0xabc"
    assert evidence["E-AMOUNT"]["source"] == "signal_events.amount"
    assert evidence["E-USD"]["source_status"] == "estimate"
    assert evidence["E-SCORE-FACTOR-1"]["value"] == "high-value transfer"
    assert any("provider completeness" in text for text in report["limitations"])


def test_report_marks_unavailable_context_and_rejects_malformed_json():
    report = build_signal_report(_signal(context_json=None))
    assert report["source_context_status"] == "unavailable"
    assert any("context_json is unavailable" in text for text in report["limitations"])
    with pytest.raises(ValueError, match="malformed"):
        build_signal_report(_signal(context_json="{not-json"))


def test_evidence_digest_is_stable_and_changes_when_source_value_changes():
    evidence = build_signal_report(_signal())["evidence"]
    assert signal_evidence_digest(evidence) == signal_evidence_digest(evidence)
    changed = [dict(item) for item in evidence]
    changed[0]["value"] = "0xchanged"
    assert signal_evidence_digest(changed) != signal_evidence_digest(evidence)


def test_numeric_scanner_excludes_urls_and_thread_markers_but_keeps_amounts():
    assert [value for value, _ in numeric_claims("1/2: $10 ETH https://x.test/42")] == [10]
    assert split_claims("1/2: Exchange A sent 10 $ETH.\n2/2: The wallet received it.") == [
        "Exchange A sent 10 $ETH.",
        "The wallet received it.",
    ]


def test_claim_validation_requires_citations_analyst_review_and_supported_numbers():
    evidence = build_signal_report(_signal())["evidence"]
    draft = "Exchange A sent 10 $ETH."
    claim_refs = [{"text": draft, "evidence_ids": ["E-FROM-LABEL", "E-AMOUNT"]}]

    passed = validate_claim_evidence(draft, evidence, claim_refs, analyst_reviewed=True)
    assert passed["status"] == "passed"
    assert "not automatically proven" in passed["scope"]

    no_attestation = validate_claim_evidence(draft, evidence, claim_refs)
    assert no_attestation["status"] == "failed"
    assert "attest" in no_attestation["reason"]

    unsupported = validate_claim_evidence(
        "Exchange A sent 999 $ETH.",
        evidence,
        [{"text": "Exchange A sent 999 $ETH.", "evidence_ids": ["E-AMOUNT"]}],
        analyst_reviewed=True,
    )
    assert unsupported["status"] == "failed"
    assert "999" in unsupported["reason"]


def test_claim_validation_detects_stale_claim_mapping_and_missing_citations():
    evidence = build_signal_report(_signal())["evidence"]
    result = validate_claim_evidence(
        "Exchange A moved funds. Wallet B received them.",
        evidence,
        [
            {"text": "Exchange A moved funds.", "evidence_ids": ["E-FROM-LABEL"]},
            {"text": "Old sentence", "evidence_ids": ["E-TO-LABEL"]},
        ],
        analyst_reviewed=True,
    )
    assert result["status"] == "failed"
    assert "changed after its evidence was selected" in result["reason"]

    missing = validate_claim_evidence(
        "Exchange A moved funds.",
        evidence,
        [{"text": "Exchange A moved funds.", "evidence_ids": []}],
        analyst_reviewed=True,
    )
    assert missing["status"] == "failed"
    assert "no evidence citation" in missing["reason"]
