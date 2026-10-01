import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from core.evidence import EvidenceStore


def _database_with_cursor(row=None):
    database = MagicMock()
    connection = database.get_connection.return_value.__enter__.return_value
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = row
    return database, connection, cursor


def test_create_record_normalizes_subject_and_serializes_payload():
    database, connection, cursor = _database_with_cursor({
        "id": "ev-1",
        "status": "verified",
        "address": "0xabc",
    })
    store = EvidenceStore(database)

    result = store.create_record(
        evidence_type="transaction",
        source="Etherscan",
        status="VERIFIED",
        chain=" Ethereum ",
        address=" 0xABC ",
        tx_hash="0xTX",
        observed_at=datetime(2026, 9, 24, tzinfo=timezone.utc),
        payload={"amount": 1},
    )

    assert result["id"] == "ev-1"
    params = cursor.execute.call_args.args[1]
    assert params[0:6] == (
        "transaction",
        "etherscan",
        "verified",
        "ethereum",
        "0xabc",
        "0xtx",
    )
    assert params[12].adapted == {"amount": 1}
    connection.commit.assert_called_once()


@pytest.mark.parametrize("status", ["", "unknown", "confirmed"])
def test_create_record_rejects_unsupported_status(status):
    store = EvidenceStore(MagicMock())
    with pytest.raises(ValueError, match="Unsupported evidence status"):
        store.create_record(
            evidence_type="label",
            source="analyst",
            status=status,
        )


def test_create_record_requires_chain_and_address_together():
    store = EvidenceStore(MagicMock())
    with pytest.raises(ValueError, match="chain and address"):
        store.create_record(
            evidence_type="label",
            source="analyst",
            status="reported",
            chain="ethereum",
        )


def test_link_to_result_is_idempotent():
    database = MagicMock()
    store = EvidenceStore(database)

    store.link_to_result(
        evidence_id="ev-1",
        result_type="wallet_investigation",
        result_id="investigation:ethereum:0xabc",
        role="supporting",
    )

    sql, params = database.execute.call_args.args
    assert "ON CONFLICT" in sql
    assert params == (
        "ev-1",
        "wallet_investigation",
        "investigation:ethereum:0xabc",
        "supporting",
    )


def test_list_for_result_returns_plain_dicts():
    database = MagicMock()
    database.fetch_all.return_value = [{"id": "ev-1"}]
    store = EvidenceStore(database)

    assert store.list_for_result(
        result_type="WALLET_INVESTIGATION",
        result_id="investigation:ethereum:0xabc",
    ) == [{"id": "ev-1"}]


def test_list_web_mentions_limits_records_to_requested_subject():
    database = MagicMock()
    database.fetch_all.return_value = [{
        "id": "ev-1",
        "payload": {"title": "Report", "snippet": "Address mentioned"},
    }]

    mentions = EvidenceStore(database).list_web_mentions(
        evidence_ids=["EV-1"],
        chain="Ethereum",
        address="0xABC",
    )

    assert mentions == [{
        "evidence_id": "ev-1",
        "title": "Report",
        "snippet": "Address mentioned",
    }]
    sql, params = database.fetch_all.call_args.args
    assert "id = ANY(%s::uuid[])" in sql
    assert "evidence_type = 'web_mention'" in sql
    assert params == (["ev-1"], "ethereum", "0xabc")


def test_is_available_checks_both_evidence_tables():
    database = MagicMock()
    database.fetch_one.return_value = {"available": True}

    assert EvidenceStore(database).is_available() is True
    assert "to_regclass" in database.fetch_one.call_args.args[0]


def test_is_available_returns_false_when_schema_is_not_installed():
    database = MagicMock()
    database.fetch_one.return_value = {"available": False}

    assert EvidenceStore(database).is_available() is False


def test_create_linked_record_inserts_and_links_in_one_committed_transaction():
    database, connection, cursor = _database_with_cursor({"id": "ev-123"})
    store = EvidenceStore(database)

    result = store.create_linked_record(
        result_type="wallet_investigation",
        result_id="investigation:ethereum:0xabc",
        role="web_mention",
        evidence_type="web_mention",
        source="web_search",
        status="reported",
        chain="Ethereum",
        address="0xABC",
        source_url="https://source.example/report",
        payload={"title": "Source"},
    )

    assert result["id"] == "ev-123"
    assert cursor.execute.call_count == 2
    link_sql, link_params = cursor.execute.call_args.args
    assert "INSERT INTO evidence_links" in link_sql
    assert link_params == (
        "ev-123",
        "wallet_investigation",
        "investigation:ethereum:0xabc",
        "web_mention",
    )
    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()


def test_create_linked_record_rolls_back_when_link_insert_fails():
    database, connection, cursor = _database_with_cursor({"id": "ev-123"})
    cursor.execute.side_effect = [None, RuntimeError("link insert failed")]

    with pytest.raises(RuntimeError, match="link insert failed"):
        EvidenceStore(database).create_linked_record(
            result_type="wallet_investigation",
            result_id="investigation:ethereum:0xabc",
            role="web_mention",
            evidence_type="web_mention",
            source="web_search",
            status="reported",
            chain="ethereum",
            address="0xabc",
        )

    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()


def test_persist_result_evidence_creates_and_links_record():
    database = MagicMock()
    database.fetch_one.side_effect = [
        {"available": True},
    ]
    connection = database.get_connection.return_value.__enter__.return_value
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"id": "ev-123"}

    result = __import__("core.evidence", fromlist=["persist_result_evidence"]).persist_result_evidence(
        result_type="wallet_investigation",
        result_id="investigation:ethereum:0xabc",
        chain="ethereum",
        address="0xabc",
        payload={"artifact": "investigation_summary.json"},
        database=database,
    )

    assert result == "ev-123"
    assert cursor.execute.call_count == 2
    connection.commit.assert_called_once()


def test_fresh_web_mentions_filter_by_subject_and_expiry():
    database = MagicMock()
    database.fetch_all.return_value = [{"id": "ev-1"}]

    result = EvidenceStore(database).list_fresh_web_mentions(
        chain="Ethereum",
        address="0xABC",
    )

    assert result == [{"id": "ev-1"}]
    sql, params = database.fetch_all.call_args.args
    assert "fresh_until > NOW()" in sql
    assert "DISTINCT ON (source_url)" in sql
    assert params == ("ethereum", "0xabc")


def test_record_web_mention_review_is_scoped_and_append_only():
    database, connection, cursor = _database_with_cursor({"id": "review-1"})

    result = EvidenceStore(database).record_web_mention_review(
        evidence_id="ev-1",
        chain="Ethereum",
        address="0xABC",
        disposition="needs_follow_up",
        notes="Check source context",
    )

    assert result == {"id": "review-1"}
    sql, params = cursor.execute.call_args.args
    assert "INSERT INTO evidence_reviews" in sql
    assert "evidence_type = 'web_mention'" in sql
    assert params == (
        "needs_follow_up",
        "Check source context",
        "ev-1",
        "ethereum",
        "0xabc",
    )
    connection.commit.assert_called_once()


def test_record_web_mention_review_rejects_unknown_disposition():
    with pytest.raises(ValueError, match="Unsupported evidence disposition"):
        EvidenceStore(MagicMock()).record_web_mention_review(
            evidence_id="ev-1",
            chain="ethereum",
            address="0xabc",
            disposition="confirmed_identity",
        )


def test_record_web_contradiction_review_is_scoped_and_append_only():
    database, connection, cursor = _database_with_cursor({"id": "review-1"})

    result = EvidenceStore(database).record_web_contradiction_review(
        evidence_a="EV-B",
        evidence_b="EV-A",
        chain="Ethereum",
        address="0xABC",
        disposition="possible_contradiction_confirmed",
        result_id="investigation:ethereum:0xabc",
        case_id=7,
        notes="Reviewed both cited sources.",
    )

    assert result == {"id": "review-1"}
    sql, params = cursor.execute.call_args.args
    assert "INSERT INTO evidence_contradiction_reviews" in sql
    assert sql.count("evidence_type = 'web_mention'") == 2
    assert params == (
        "ethereum",
        "0xabc",
        "ev-a",
        "ev-b",
        "possible_contradiction_confirmed",
        "investigation:ethereum:0xabc",
        7,
        "Reviewed both cited sources.",
        "ev-a",
        "ethereum",
        "0xabc",
        "ev-b",
        "ethereum",
        "0xabc",
    )
    connection.commit.assert_called_once()


@pytest.mark.parametrize(
    "evidence_a,evidence_b,disposition",
    [
        ("ev-1", "ev-1", "not_a_contradiction"),
        ("ev-1", "ev-2", "confirmed_identity"),
    ],
)
def test_record_web_contradiction_review_rejects_invalid_pair_or_disposition(
    evidence_a, evidence_b, disposition
):
    with pytest.raises(ValueError):
        EvidenceStore(MagicMock()).record_web_contradiction_review(
            evidence_a=evidence_a,
            evidence_b=evidence_b,
            chain="ethereum",
            address="0xabc",
            disposition=disposition,
        )


def test_list_latest_web_contradiction_reviews_uses_pair_and_subject_scope():
    database = MagicMock()
    database.fetch_all.return_value = [{
        "evidence_a": "ev-a",
        "evidence_b": "ev-b",
        "disposition": "not_a_contradiction",
    }]

    reviews = EvidenceStore(database).list_latest_web_contradiction_reviews(
        evidence_pairs=[("EV-B", "EV-A")],
        chain="Ethereum",
        address="0xABC",
    )

    assert reviews[0]["disposition"] == "not_a_contradiction"
    sql, params = database.fetch_all.call_args.args
    assert "DISTINCT ON (review.evidence_a, review.evidence_b)" in sql
    assert params == (["ev-a"], ["ev-b"], "ethereum", "0xabc")


def test_list_latest_reviews_returns_empty_for_no_evidence_ids():
    database = MagicMock()

    assert EvidenceStore(database).list_latest_web_mention_reviews([]) == []
    database.fetch_all.assert_not_called()


def test_list_latest_reviews_queries_most_recent_decision():
    database = MagicMock()
    database.fetch_all.return_value = [{"evidence_id": "ev-1", "disposition": "relevant"}]

    reviews = EvidenceStore(database).list_latest_web_mention_reviews(["ev-1"])

    assert reviews[0]["disposition"] == "relevant"
    sql, params = database.fetch_all.call_args.args
    assert "DISTINCT ON (evidence_id)" in sql
    assert params == (["ev-1"],)
