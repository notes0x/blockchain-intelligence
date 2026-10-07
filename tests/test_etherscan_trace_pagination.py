from unittest.mock import Mock

import pytest

from wallet_investigator import EtherscanClient


def make_client():
    client = EtherscanClient.__new__(EtherscanClient)
    client.rate_limit = 0.0
    client._last_req = 0.0
    return client


def records(start, count):
    return [
        {"blockNumber": str(index), "hash": f"0x{index:064x}"}
        for index in range(start, start + count)
    ]


def test_page_paginator_fetches_following_pages_until_short_page():
    client = make_client()
    responses = [records(0, 2), records(2, 1)]
    requests = []

    def get_page(params):
        requests.append(params.copy())
        return {"status": "1", "message": "OK", "result": responses.pop(0)}

    client._get = get_page

    result = client._paginate_by_page(
        {"module": "account", "action": "txlist", "address": "0xabc"},
        page_size=2,
    )

    assert len(result) == 3
    assert [request["page"] for request in requests] == [1, 2]
    assert [request["offset"] for request in requests] == [2, 2]
    assert all(request["sort"] == "asc" for request in requests)


def test_page_paginator_requests_empty_page_after_full_final_page():
    client = make_client()
    responses = [records(0, 2), []]
    requests = []

    def get_page(params):
        requests.append(params["page"])
        return {"status": "1", "message": "OK", "result": responses.pop(0)}

    client._get = get_page

    result = client._paginate_by_page({}, page_size=2)

    assert len(result) == 2
    assert requests == [1, 2]


def test_page_paginator_accepts_etherscan_no_transactions_response():
    client = make_client()
    client._get = lambda params: {
        "status": "0",
        "message": "No transactions found",
        "result": "No transactions found",
    }

    assert client._paginate_by_page({}, page_size=2) == []


def test_page_paginator_respects_total_max_records_exactly():
    client = make_client()
    requests = []

    def get_page(params):
        requests.append(params.copy())
        return {"status": "1", "message": "OK", "result": records(
            (params["page"] - 1) * 2, params["offset"]
        )}

    client._get = get_page

    result = client._paginate_by_page({}, max_records=3, page_size=2)

    assert len(result) == 3
    assert [request["offset"] for request in requests] == [2, 1]
    assert [request["page"] for request in requests] == [1, 2]


def test_page_paginator_deduplicates_overlap_between_pages():
    client = make_client()
    first, duplicate, later = records(0, 3)
    responses = [[first, duplicate], [duplicate, later], []]
    client._get = lambda params: {
        "status": "1",
        "message": "OK",
        "result": responses.pop(0),
    }

    result = client._paginate_by_page({}, page_size=2)

    assert result == [first, duplicate, later]


def test_page_paginator_fails_explicitly_when_provider_repeats_a_page():
    client = make_client()
    repeated_page = records(0, 2)
    client._get = lambda params: {
        "status": "1",
        "message": "OK",
        "result": repeated_page,
    }

    with pytest.raises(RuntimeError, match="no new records"):
        client._paginate_by_page({}, page_size=2)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ({"status": "1", "message": "OK"}, "missing result"),
        ({"status": "1", "message": "OK", "result": ""}, "result type"),
        ({"status": "1", "message": "OK", "result": {}}, "result type"),
        ({"status": "1", "message": "OK", "result": [None]}, "record type"),
    ],
)
def test_page_paginator_rejects_malformed_provider_responses(response, message):
    client = make_client()
    client._get = lambda params: response

    with pytest.raises(RuntimeError, match=message):
        client._paginate_by_page({}, page_size=2)


def test_page_paginator_propagates_api_errors():
    client = make_client()

    def fail(params):
        raise ConnectionError("Etherscan unavailable")

    client._get = fail

    with pytest.raises(ConnectionError, match="Etherscan unavailable"):
        client._paginate_by_page({}, page_size=2)


@pytest.mark.parametrize(
    ("max_records", "page_size", "message"),
    [
        (0, 0, "page_size"),
        (-1, 2, "max_records"),
    ],
)
def test_page_paginator_rejects_invalid_limits(max_records, page_size, message):
    client = make_client()

    with pytest.raises(ValueError, match=message):
        client._paginate_by_page(
            {}, max_records=max_records, page_size=page_size
        )


@pytest.mark.parametrize(
    ("method_name", "expected_action"),
    [
        ("get_normal_transactions_paged", "txlist"),
        ("get_internal_transactions_paged", "txlistinternal"),
        ("get_erc20_transfers_paged", "tokentx"),
    ],
)
def test_trace_fetch_helpers_use_paged_path(method_name, expected_action):
    client = make_client()
    client._paginate_by_page = Mock(return_value=[])

    getattr(client, method_name)("0xabc", max_records=12)

    params = client._paginate_by_page.call_args.args[0]
    assert params["action"] == expected_action
    assert params["address"] == "0xabc"
    assert client._paginate_by_page.call_args.kwargs == {
        "max_records": 12,
        "end_block": EtherscanClient.TRACE_MAX_BLOCK,
    }


def test_erc20_trace_fetch_helper_forwards_start_block_and_contract():
    client = make_client()
    client._paginate_by_page = Mock(return_value=[])

    client.get_erc20_transfers_paged(
        "0xabc",
        start_block=123,
        contract_address="0xtoken",
        max_records=12,
        end_block=456,
    )

    params = client._paginate_by_page.call_args.args[0]
    assert params["startblock"] == 123
    assert params["contractaddress"] == "0xtoken"
    assert client._paginate_by_page.call_args.kwargs == {
        "max_records": 12,
        "end_block": 456,
    }


def test_trace_fetch_helpers_forward_block_range():
    client = make_client()
    client._paginate_by_page = Mock(return_value=[])

    client.get_normal_transactions_paged(
        "0xabc", start_block=123, max_records=15, end_block=456
    )

    params = client._paginate_by_page.call_args.args[0]
    assert params["startblock"] == 123
    assert client._paginate_by_page.call_args.kwargs == {
        "max_records": 15,
        "end_block": 456,
    }


def test_page_paginator_rejects_reversed_block_range():
    client = make_client()

    with pytest.raises(ValueError, match="block range"):
        client._paginate_by_page(
            {"startblock": 20}, end_block=10, page_size=2
        )


def test_page_paginator_sends_requested_block_interval():
    client = make_client()
    requests = []
    client._get = lambda params: (
        requests.append(params.copy()) or
        {"status": "0", "message": "No transactions found", "result": []}
    )

    assert client._paginate_by_page(
        {"startblock": 12}, end_block=20, page_size=2
    ) == []
    assert requests[0]["startblock"] == 12
    assert requests[0]["endblock"] == 20
