import pandas as pd

from wallet_investigator import (
    ChainAwareLabelEnricher,
    ClusterAnalyzer,
    get_known_label,
    get_known_labels_for_chain,
)
from multi_hop_tracer import NodeClassifier


ADDRESS = "0x1234567890abcdef1234567890abcdef12345678"
ETH_LABEL = {"label": "Ethereum mixer", "category": "mixer"}
POLYGON_LABEL = {"label": "Polygon exchange", "category": "cex"}


def test_known_labels_are_filtered_by_chain():
    labels = {
        ADDRESS: ETH_LABEL,
        f"polygon:{ADDRESS}": POLYGON_LABEL,
        f"arbitrum:{ADDRESS}": {"label": "Arbitrum bridge", "category": "bridge"},
    }

    assert get_known_labels_for_chain("ethereum", labels) == {ADDRESS: ETH_LABEL}
    assert get_known_labels_for_chain("POLYGON", labels) == {ADDRESS: POLYGON_LABEL}
    assert get_known_label(ADDRESS, "polygon", labels) == POLYGON_LABEL
    assert get_known_label(ADDRESS, "arbitrum", labels)["category"] == "bridge"
    assert get_known_label(ADDRESS, "base", labels) == {}


def test_chain_aware_enricher_does_not_leak_ethereum_labels(monkeypatch):
    import wallet_investigator

    monkeypatch.setattr(
        wallet_investigator,
        "KNOWN_LABELS",
        {
            ADDRESS: ETH_LABEL,
            f"polygon:{ADDRESS}": POLYGON_LABEL,
        },
    )
    ethereum = ChainAwareLabelEnricher(chain="ethereum")
    polygon = ChainAwareLabelEnricher(chain="polygon")

    assert ethereum.lookup(ADDRESS)["label"] == "Ethereum mixer"
    assert ethereum.lookup(ADDRESS)["is_mixer"] is True
    assert polygon.lookup(ADDRESS)["label"] == "Polygon exchange"
    assert polygon.lookup(ADDRESS)["is_mixer"] is False


def test_cluster_risk_taint_uses_enricher_chain(monkeypatch):
    import wallet_investigator

    monkeypatch.setattr(
        wallet_investigator,
        "KNOWN_LABELS",
        {
            ADDRESS: ETH_LABEL,
            f"polygon:{ADDRESS}": POLYGON_LABEL,
        },
    )
    clusters = {ADDRESS: 1, "0xabcdefabcdefabcdefabcdefabcdefabcdefabcd": 1}
    hops = pd.DataFrame()

    polygon_report = ClusterAnalyzer(
        ChainAwareLabelEnricher(chain="polygon")
    ).cluster_report(clusters, hops)
    ethereum_report = ClusterAnalyzer(
        ChainAwareLabelEnricher(chain="ethereum")
    ).cluster_report(clusters, hops)

    assert bool(polygon_report.iloc[0]["contains_known_bad"]) is False
    assert bool(ethereum_report.iloc[0]["contains_known_bad"]) is True


def test_node_classifier_does_not_halt_on_an_ethereum_only_label(monkeypatch):
    import wallet_investigator

    monkeypatch.setattr(wallet_investigator, "KNOWN_LABELS", {ADDRESS: ETH_LABEL})

    class Eth:
        def get_code(self, address):
            return b""

        def get_transaction_count(self, address):
            return 0

    class Etherscan:
        chain_name = "polygon"

        def get_normal_transactions_probe(self, address):
            return []

        def _get(self, params):
            return {"result": []}

    result = NodeClassifier(
        enricher=ChainAwareLabelEnricher(chain="polygon"),
        w3=type("Web3Stub", (), {"eth": Eth()})(),
        etherscan=Etherscan(),
    ).classify(ADDRESS)

    assert result["classification"] == "wallet"
    assert result["should_expand"] is True


def test_node_classifier_halts_on_matching_chain_supplement(monkeypatch):
    import wallet_investigator

    monkeypatch.setattr(
        wallet_investigator,
        "KNOWN_LABELS",
        {f"polygon:{ADDRESS}": {"label": "Polygon bridge", "category": "bridge"}},
    )

    class Etherscan:
        chain_name = "polygon"

        def get_normal_transactions_probe(self, address):
            raise AssertionError("Known bridge should halt before volume probing")

    result = NodeClassifier(
        enricher=ChainAwareLabelEnricher(chain="polygon"),
        w3=None,
        etherscan=Etherscan(),
    ).classify(ADDRESS)

    assert result["classification"] == "bridge"
    assert result["should_expand"] is False
