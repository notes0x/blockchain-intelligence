import pytest

from multi_hop_tracer import MultiHopTracer, _parse_trace_cli_args


ADDRESS = "0x1234567890123456789012345678901234567890"


def test_trace_cli_preserves_current_defaults():
    options = _parse_trace_cli_args([ADDRESS])

    assert options["start_block"] == 0
    assert options["end_block"] == 99_999_999
    assert options["seed_max_records"] == 0
    assert options["trace_tokens"] is True


def test_trace_cli_accepts_fetch_scope_controls():
    options = _parse_trace_cli_args([
        ADDRESS,
        "forward",
        "2",
        "20",
        "ethereum",
        "",
        "--start-block",
        "100",
        "--end-block",
        "200",
        "--seed-record-cap",
        "5000",
        "--no-token-tracing",
    ])

    assert options["start_block"] == 100
    assert options["end_block"] == 200
    assert options["seed_max_records"] == 5000
    assert options["trace_tokens"] is False


def test_trace_record_cap_is_seed_specific_and_preserves_downstream_cap():
    assert MultiHopTracer._record_cap_for_depth(0, 5000) == 5000
    assert MultiHopTracer._record_cap_for_depth(1, 5000) == MultiHopTracer.MAX_BFS_RECORDS
    assert MultiHopTracer._record_cap_for_depth(0, 0) == 0


@pytest.mark.parametrize(
    ("start_block", "end_block", "seed_max_records", "message"),
    [
        (-1, 20, 0, "block range"),
        (20, 10, 0, "block range"),
        (0, 20, -1, "seed_max_records"),
    ],
)
def test_trace_rejects_invalid_fetch_scope(
    start_block, end_block, seed_max_records, message
):
    tracer = MultiHopTracer.__new__(MultiHopTracer)

    with pytest.raises(ValueError, match=message):
        tracer.trace(
            "0x123",
            start_block=start_block,
            end_block=end_block,
            seed_max_records=seed_max_records,
        )


@pytest.mark.parametrize(
    "args",
    [
        [ADDRESS, "--start-block", "-1"],
        [ADDRESS, "--start-block", "20", "--end-block", "10"],
        [ADDRESS, "--seed-record-cap", "-1"],
    ],
)
def test_trace_cli_rejects_invalid_fetch_scope(args):
    with pytest.raises(SystemExit):
        _parse_trace_cli_args(args)
