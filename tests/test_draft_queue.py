from unittest.mock import patch

import pytest

from core.reporting import build_signal_report, signal_evidence_digest
from draft_queue import DraftQueue


def test_approval_requires_cited_review_and_does_not_claim_publication():
    queue = DraftQueue.__new__(DraftQueue)
    draft = "Wallet moved 10 $ETH."
    signal = {
        "id": 42,
        "chain": "ethereum",
        "tweet_draft": draft,
        "tweet_status": "drafted",
        "pattern_type": "cex_withdrawal_hold",
        "tx_hash": "0xabc",
        "from_address": "0xfrom",
        "to_address": "0xto",
        "token_symbol": "ETH",
        "amount": 10,
        "context_json": {"token_symbol": "ETH", "amount": 10},
    }
    latest = {
        "draft_snapshot": draft,
        "details_json": {
            "analyst_reviewed": True,
            "evidence_sha256": signal_evidence_digest(
                build_signal_report(signal)["evidence"]
            ),
            "claim_evidence": [{
                "text": draft,
                "evidence_ids": ["E-AMOUNT"],
            }],
        },
    }

    with patch("draft_queue.db") as database:
        database.fetch_one.side_effect = [signal, latest]
        queue.approve_signal(42)

    sql, params = database.execute.call_args_list[0].args
    assert "tweet_status = 'approved'" in sql
    assert "published_at" not in sql
    assert params[:2] == (42, draft)
    assert "INSERT INTO signal_workflow_events" in sql
    assert "validation_status" in params[3]
    assert "passed" in params[3]


def test_cli_approval_refuses_unreviewed_draft():
    queue = DraftQueue.__new__(DraftQueue)
    signal = {
        "id": 42,
        "chain": "ethereum",
        "tweet_draft": "Wallet moved 10 $ETH.",
        "tweet_status": "drafted",
        "pattern_type": "cex_withdrawal_hold",
        "token_symbol": "ETH",
        "amount": 10,
        "context_json": {"token_symbol": "ETH", "amount": 10},
    }
    with patch("draft_queue.db") as database:
        database.fetch_one.side_effect = [
            signal,
            {
                "draft_snapshot": signal["tweet_draft"],
                "details_json": {
                    "validation_status": "unverified",
                    "evidence_sha256": signal_evidence_digest(
                        build_signal_report(signal)["evidence"]
                    ),
                },
            },
        ]
        with pytest.raises(ValueError, match="not ready for approval"):
            queue.approve_signal(42)
        database.execute.assert_not_called()
