import json
from datetime import datetime, timezone

from core.contracts import (
    AddressRef,
    EvidenceRef,
    ProviderState,
    investigation_envelope,
    trace_envelope,
)


def test_address_ref_normalizes_chain_and_address():
    ref = AddressRef(" Ethereum ", " 0xABC ")
    assert ref.to_dict()["chain"] == "ethereum"
    assert ref.to_dict()["address"] == "0xabc"


def test_evidence_ref_preserves_provenance_and_serializes_time():
    evidence = EvidenceRef(
        evidence_id="ev-1",
        evidence_type="transaction",
        source="etherscan",
        status="verified",
        chain="ethereum",
        tx_hash="0x123",
        retrieved_at=datetime(2026, 9, 24, tzinfo=timezone.utc),
    )
    result = evidence.to_dict()
    assert result["source"] == "etherscan"
    assert result["status"] == "verified"
    assert result["retrieved_at"].startswith("2026-09-24T00:00:00")


def test_provider_state_distinguishes_unavailable_from_empty():
    unavailable = ProviderState("unavailable", "etherscan").to_dict()
    empty = ProviderState("empty", "etherscan").to_dict()
    assert unavailable["status"] != empty["status"]


def test_investigation_envelope_has_version_and_is_json_safe():
    envelope = investigation_envelope(
        "inv-1",
        "completed_with_warnings",
        {"chain": "ethereum", "address": "0xabc"},
        generated_at=datetime(2026, 9, 24, tzinfo=timezone.utc),
        payload={"identity": {"confidence": 0.75}},
        warnings=[{"code": "PRICE_LOOKUP_UNAVAILABLE"}],
    )
    result = envelope.to_dict()
    assert result["schema_version"] == "1.0"
    assert result["result_type"] == "wallet_investigation"
    assert result["warnings"][0]["code"] == "PRICE_LOOKUP_UNAVAILABLE"
    json.dumps(result)


def test_trace_envelope_has_explicit_sections_and_json_output():
    envelope = trace_envelope(
        "trace-1",
        "completed",
        {"chain": "ethereum", "direction": "forward"},
        nodes=[{"address": "0xabc", "expansion_status": "halted"}],
        summary={"halted_nodes": 1},
        token_triage={
            "status": "available",
            "positions": [{"chain": "ethereum", "contract_address": "0xtoken"}],
        },
    )
    result = json.loads(envelope.to_json())
    assert result["result_type"] == "multi_hop_trace"
    assert result["nodes"][0]["expansion_status"] == "halted"
    assert result["edges"] == []
    assert result["summary"]["halted_nodes"] == 1
    assert result["token_triage"]["status"] == "available"
