from unittest.mock import MagicMock

from core.web_intelligence import WebIntelligenceService


def test_search_is_explicitly_not_configured_without_an_endpoint():
    service = WebIntelligenceService(endpoint="", api_key="", client=MagicMock())

    result = service.search_address(address="0xABC", chain="Ethereum")

    assert result["status"] == "not_configured"
    assert result["mentions"] == []


def test_search_deduplicates_results_and_persists_reported_mentions():
    client = MagicMock()
    response = MagicMock()
    response.json.return_value = {
        "results": [
            {"title": "First", "url": "https://news.example/a", "snippet": "A"},
            {"title": "Duplicate", "url": "https://news.example/a", "snippet": "B"},
            {"title": "Second", "url": "https://blog.example/b", "description": "C"},
        ]
    }
    client.post.return_value = response
    evidence = MagicMock()
    evidence.is_available.return_value = False
    evidence.create_linked_record.side_effect = [{"id": "ev-1"}, {"id": "ev-2"}]
    service = WebIntelligenceService(
        endpoint="https://search.example/api",
        api_key="secret",
        client=client,
        evidence_store=evidence,
    )

    result = service.search_address(
        address="0xABC",
        chain="Ethereum",
        result_id="investigation:ethereum:0xabc",
    )

    assert result["status"] == "available"
    assert len(result["mentions"]) == 2
    assert result["evidence_ids"] == ["ev-1", "ev-2"]
    assert result["summary"]["claim_status"] == "reported"
    assert len(result["summary"]["citations"]) == 2
    assert result["mentions"][0]["address_match_status"] == "query_match_unverified"
    assert client.post.call_args.kwargs["json"] == {
        "query": '"0xabc"',
        "max_results": 20,
        "search_depth": "basic",
        "topic": "general",
    }
    assert client.post.call_args.kwargs["headers"]["Authorization"].startswith("Bearer ")
    assert all(call.kwargs["chain"] == "ethereum" for call in evidence.create_linked_record.call_args_list)
    assert all(call.kwargs["status"] == "reported" for call in evidence.create_linked_record.call_args_list)


def test_provider_failure_is_explicit():
    client = MagicMock()
    client.post.side_effect = TimeoutError("timed out")
    service = WebIntelligenceService(
        endpoint="https://search.example/api",
        api_key="secret",
        client=client,
    )

    result = service.search_address(address="0xabc")

    assert result["status"] == "failed"
    assert result["mentions"] == []


def test_empty_search_has_no_claim_summary():
    service = WebIntelligenceService(endpoint="", api_key="", client=MagicMock())

    result = service.search_address(address="0xabc")

    assert result["summary"] is None


def test_synthesis_accepts_only_exact_quotes_with_valid_evidence_ids():
    client = MagicMock()
    response = MagicMock()
    response.content = [MagicMock(
        type="text",
        text='{"excerpts":[{"text":"wallet reported in article","evidence_id":"ev-1"}]}',
    )]
    client.messages.create.return_value = response
    service = WebIntelligenceService(
        endpoint="https://search.example/api",
        api_key="secret",
        client=MagicMock(),
        evidence_store=MagicMock(),
        llm_enabled=True,
        llm_client=client,
    )

    result = service._synthesize_excerpts([{
        "evidence_id": "ev-1",
        "title": "Source",
        "url": "https://source.example/item",
        "snippet": "A wallet reported in article by the source.",
    }])

    assert result["status"] == "available"
    assert result["excerpts"] == [{
        "text": "wallet reported in article",
        "evidence_id": "ev-1",
        "title": "Source",
        "url": "https://source.example/item",
        "claim_status": "reported",
        "human_review_required": True,
    }]


def test_synthesis_rejects_paraphrase_or_invalid_citation():
    client = MagicMock()
    response = MagicMock()
    response.content = [MagicMock(
        type="text",
        text='{"excerpts":[{"text":"This wallet is owned by Example","evidence_id":"ev-1"}]}',
    )]
    client.messages.create.return_value = response
    service = WebIntelligenceService(
        endpoint="https://search.example/api",
        api_key="secret",
        client=MagicMock(),
        llm_enabled=True,
        llm_client=client,
    )

    result = service._synthesize_excerpts([{
        "evidence_id": "ev-1",
        "title": "Source",
        "url": "https://source.example/item",
        "snippet": "The article mentions this address.",
    }])

    assert result["status"] == "rejected"
    assert result["excerpts"] == []


def test_synthesis_is_disabled_by_default():
    service = WebIntelligenceService(
        endpoint="https://search.example/api",
        api_key="secret",
        llm_enabled=False,
    )

    result = service._synthesize_excerpts([])

    assert result["status"] == "disabled"
    assert result["excerpts"] == []


def test_synthesis_returns_empty_when_search_found_no_mentions():
    service = WebIntelligenceService(
        endpoint="https://search.example/api",
        api_key="secret",
        llm_enabled=True,
        llm_client=MagicMock(),
    )

    result = service._synthesize_excerpts([])

    assert result["status"] == "empty"
    assert result["excerpts"] == []


def test_search_rejects_unsafe_source_url_schemes():
    service = WebIntelligenceService(endpoint="", api_key="")

    mentions = service._parse_mentions({
        "results": [
            {"title": "Unsafe", "url": "javascript:alert(1)"},
            {"title": "Safe", "url": "https://source.example/article"},
        ]
    })

    assert [mention["title"] for mention in mentions] == ["Safe"]


def test_malformed_provider_web_pages_payload_returns_no_mentions():
    service = WebIntelligenceService(endpoint="", api_key="")

    assert service._parse_mentions({"webPages": None}) == []


def test_tavily_results_map_content_domain_and_publish_date():
    service = WebIntelligenceService(endpoint="", api_key="")

    mentions = service._parse_mentions({
        "results": [{
            "title": "Address mentioned",
            "url": "https://news.example/report",
            "content": "The article includes the wallet address.",
            "published_date": "2025-01-02",
        }]
    })

    assert mentions == [{
        "title": "Address mentioned",
        "url": "https://news.example/report",
        "snippet": "The article includes the wallet address.",
        "source_domain": "news.example",
        "published_at": "2025-01-02",
        "claim_status": "reported",
    }]


def test_source_and_relevance_classification_explains_observable_signals():
    classified = WebIntelligenceService._classify_mentions(
        [
            {
                "title": "Official incident update",
                "url": "https://bitget.com/support/articles/incident",
                "snippet": "The report discusses 0xabc and the related wallet.",
            },
            {
                "title": "Wallet flow investigation",
                "url": "https://nansen.ai/reports/example",
                "snippet": "Analysis of 0xdef in a fund flow.",
            },
            {
                "title": "Incident background",
                "url": "https://news.example/incident",
                "snippet": "General details without an address in the excerpt.",
            },
            {
                "title": "Unknown",
                "url": "https://unknown.example/result",
                "snippet": "",
            },
        ],
        "0xabc",
        {"0xdef"},
    )

    assert classified[0]["source_type"]["code"] == "primary_official"
    assert classified[0]["relevance"]["code"] == "direct"
    assert "Exact target address" in classified[0]["relevance"]["reason"]
    assert classified[1]["source_type"]["code"] == "blockchain_intelligence"
    assert classified[1]["relevance"]["code"] == "related"
    assert "top funder or recipient" in classified[1]["relevance"]["reason"]
    assert classified[2]["source_type"]["code"] == "unclassified"
    assert classified[2]["relevance"]["code"] == "contextual"
    assert classified[3]["relevance"]["code"] == "noise"
    assert classified[0]["source_type"]["tier"] == 1
    assert classified[1]["source_type"]["tier"] == 2


def test_publisher_tiers_rank_before_unclassified_results_stably():
    mentions = [
        {"title": "Unlisted source", "source_type": {"tier": None}},
        {"title": "News", "source_type": {"tier": 3}},
        {"title": "Official", "source_type": {"tier": 1}},
        {"title": "Analyst", "source_type": {"tier": 4}},
        {"title": "Other news", "source_type": {"tier": 3}},
        {"title": "Social", "source_type": {"tier": 5}},
    ]

    ranked = WebIntelligenceService._prioritize_mentions(mentions)

    assert [mention["title"] for mention in ranked] == [
        "Official",
        "News",
        "Other news",
        "Analyst",
        "Social",
        "Unlisted source",
    ]


def test_search_ranks_up_to_twenty_candidates_then_returns_requested_limit():
    client = MagicMock()
    response = MagicMock()
    response.json.return_value = {
        "results": [
            {
                "title": "Unclassified wallet page",
                "url": "https://unknown.example/wallet",
                "content": "A wallet profile.",
            },
            {
                "title": "Blockchain analysis",
                "url": "https://nansen.ai/report",
                "content": "Analysis of the queried address.",
            },
            {
                "title": "Official incident notice",
                "url": "https://bitget.com/support/incident",
                "content": "The queried address is referenced.",
            },
        ]
    }
    client.post.return_value = response
    evidence = MagicMock()
    evidence.create_record.side_effect = [{"id": "ev-1"}, {"id": "ev-2"}]
    service = WebIntelligenceService(
        endpoint="https://api.tavily.com/search",
        api_key="secret",
        max_results=2,
        client=client,
        evidence_store=evidence,
    )

    result = service.search_address(address="0xabc")

    assert client.post.call_args.kwargs["json"]["max_results"] == 20
    assert [mention["source_type"]["tier"] for mention in result["mentions"]] == [1, 2]
    assert [mention["title"] for mention in result["mentions"]] == [
        "Official incident notice",
        "Blockchain analysis",
    ]


def test_search_uses_tavily_keyless_mode_without_an_api_key():
    client = MagicMock()
    response = MagicMock()
    response.json.return_value = {"results": []}
    client.post.return_value = response
    service = WebIntelligenceService(
        endpoint="https://api.tavily.com/search",
        api_key="",
        client=client,
        evidence_store=MagicMock(),
    )

    service.search_address(address="0xabc")

    assert client.post.call_args.kwargs["headers"] == {
        "Content-Type": "application/json",
        "X-Tavily-Access-Mode": "keyless",
    }


def test_fresh_persisted_mentions_are_reused_without_provider_call():
    client = MagicMock()
    evidence = MagicMock()
    evidence.is_available.return_value = True
    evidence.list_fresh_web_mentions.return_value = [{
        "id": "ev-cached",
        "source_url": "https://news.example/article",
        "payload": {
            "title": "Cached article",
            "url": "https://news.example/article",
            "snippet": "A saved source excerpt.",
            "source_domain": "news.example",
        },
    }]
    service = WebIntelligenceService(
        endpoint="",
        api_key="",
        client=client,
        evidence_store=evidence,
    )

    result = service.search_address(
        address="0xABC",
        chain="Ethereum",
        result_id="investigation:ethereum:0xabc",
    )

    assert result["status"] == "available"
    assert result["cache_status"] == "fresh"
    assert result["evidence_ids"] == ["ev-cached"]
    client.get.assert_not_called()
    evidence.link_to_result.assert_called_once()
