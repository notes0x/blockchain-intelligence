"""
tests/test_entity_manager.py
Tests the module-level importable functions in entity_manager.py:
add_entity, assign_address, resolve_address, write_investigation_to_db —
plus the rule that every address is lowercased before any DB write.
"""

from unittest.mock import MagicMock

import pytest

import entity_manager
from entity_manager import (
    add_entity,
    assign_address,
    resolve_address,
    write_investigation_to_db,
)
from tests.conftest import make_mock_db


MIXED_CASE_ADDR = "0xAbCdEf1234567890aBcDeF1234567890AbCdEf12"


@pytest.fixture
def em_db(monkeypatch):
    """Patch the db object entity_manager uses with a fully mocked one."""
    mdb = make_mock_db(cursor_fetchone=(42,))
    for attr in ("get_connection", "execute", "fetch_one", "fetch_all"):
        monkeypatch.setattr(entity_manager.db, attr, getattr(mdb, attr))
    return mdb


def _executed_params(mdb):
    """All (sql, params) pairs run through the mocked cursor."""
    return [
        (c.args[0], c.args[1] if len(c.args) > 1 else None)
        for c in mdb.mock_cursor.execute.call_args_list
    ]


class TestAddEntity:
    def test_returns_integer_entity_id(self, em_db):
        entity_id = add_entity("Test Whale", "whale")
        assert isinstance(entity_id, int)
        assert entity_id == 42

    def test_invalid_entity_type_raises(self, em_db):
        with pytest.raises(ValueError):
            add_entity("Bad Type Entity", "not_a_real_type")

    @pytest.mark.parametrize("etype", [
        "exchange", "market_maker", "institution", "whale",
        "protocol", "fund", "retail", "unknown",
    ])
    def test_all_valid_types_accepted(self, em_db, etype):
        assert add_entity(f"Entity {etype}", etype) == 42


class TestAssignAddress:
    def test_does_not_raise_on_valid_inputs(self, em_db):
        assign_address(MIXED_CASE_ADDR, 1, "Test Label")

    def test_address_lowercased_before_write(self, em_db):
        assign_address(MIXED_CASE_ADDR, 1, "Test Label")
        for sql, params in _executed_params(em_db):
            address_param = params[0] if "INSERT INTO addresses" in sql else params[1]
            assert address_param == MIXED_CASE_ADDR.lower()

    def test_writes_addresses_and_labels(self, em_db):
        assign_address(MIXED_CASE_ADDR, 1, "Test Label",
                       source="investigator", confidence=0.9)
        sqls = [sql for sql, _ in _executed_params(em_db)]
        assert any("INSERT INTO addresses" in s for s in sqls)
        assert any("INSERT INTO address_labels" in s for s in sqls)
        em_db.mock_conn.commit.assert_called()


class TestResolveAddress:
    def test_does_not_raise_on_valid_inputs(self, em_db):
        resolve_address(MIXED_CASE_ADDR, 7)

    def test_address_lowercased_before_write(self, em_db):
        resolve_address(MIXED_CASE_ADDR, 7)
        sql, params = _executed_params(em_db)[0]
        assert "UPDATE addresses" in sql
        # params are (entity_id, address, chain)
        assert params[1] == MIXED_CASE_ADDR.lower()
        assert params[2] == "ethereum"

    def test_chain_scopes_resolution(self, em_db):
        resolve_address(MIXED_CASE_ADDR, 7, chain="polygon")
        sql, params = _executed_params(em_db)[0]
        assert "chain = %s" in sql
        assert params == (7, MIXED_CASE_ADDR.lower(), "polygon")


class TestWriteInvestigationToDb:
    def test_minimal_report_returns_summary(self, em_db,
                                             sample_report_dict):
        em_db.fetch_one.return_value = {"id": 7}  # entity already exists
        result = write_investigation_to_db(
            report=sample_report_dict,
            entity_name="Test Wallet",
            entity_type="whale",
        )
        assert result["entity_id"] == 7
        assert result["address"] == sample_report_dict["address"].lower()
        assert result["label"] == "Test Wallet"
        assert result["flags_count"] == 1

    def test_address_lowercased_before_write(self, em_db,
                                              sample_report_dict):
        em_db.fetch_one.return_value = {"id": 7}
        write_investigation_to_db(sample_report_dict, "Test Wallet", "whale")
        addr_params = [
            params for sql, params in _executed_params(em_db)
            if "INSERT INTO addresses" in sql
        ]
        assert addr_params, "no addresses INSERT executed"
        assert addr_params[0][0] == sample_report_dict["address"].lower()

    def test_creates_entity_when_missing(self, em_db, sample_report_dict):
        em_db.fetch_one.return_value = None  # no existing entity
        result = write_investigation_to_db(
            sample_report_dict, "Brand New Entity", "whale")
        # add_entity() path returns the mocked cursor id
        assert result["entity_id"] == 42

    def test_sanctions_flag_drives_category(self, em_db,
                                             sample_report_dict):
        em_db.fetch_one.return_value = {"id": 7}
        sample_report_dict["risk_flags"] = [
            {"rule": "SANCTIONS_HIT", "severity": "critical"},
        ]
        result = write_investigation_to_db(
            sample_report_dict, "Sanctioned Wallet", "unknown")
        assert result["category"] == "sanctioned"

    def test_mixer_flag_drives_category(self, em_db, sample_report_dict):
        em_db.fetch_one.return_value = {"id": 7}
        sample_report_dict["risk_flags"] = [
            {"rule": "MIXER_INTERACTION", "severity": "high"},
        ]
        result = write_investigation_to_db(
            sample_report_dict, "Mixer Wallet", "unknown")
        assert result["category"] == "mixer"

    def test_failure_returns_empty_dict_never_raises(self, em_db):
        """Fail-safe contract: bad report → {} (no exception)."""
        result = write_investigation_to_db(
            report={},  # missing 'address' key entirely
            entity_name="X", entity_type="whale")
        assert result == {}

    def test_signal_event_id_wires_update(self, em_db,
                                           sample_report_dict):
        em_db.fetch_one.return_value = {"id": 7}
        write_investigation_to_db(
            sample_report_dict, "Test Wallet", "whale",
            signal_event_id=99)
        sqls = [sql for sql, _ in _executed_params(em_db)]
        assert any("UPDATE signal_events" in s for s in sqls)


class TestEntityManagerClass:
    def test_get_entity_by_address_lowercases_lookup(self, em_db):
        em_db.fetch_one.return_value = None
        em = entity_manager.EntityManager()
        em.get_entity_by_address(MIXED_CASE_ADDR)
        _, kwargs = em_db.fetch_one.call_args
        args = em_db.fetch_one.call_args.args
        assert args[1][0] == MIXED_CASE_ADDR.lower()
        assert args[1][1] == "ethereum"

    def test_get_entity_by_address_scopes_lookup_by_chain(self, em_db):
        em_db.fetch_one.return_value = None
        entity_manager.EntityManager().get_entity_by_address(
            MIXED_CASE_ADDR, chain="arbitrum"
        )
        sql, params = em_db.fetch_one.call_args.args
        assert "a.chain = %s" in sql
        assert params == (MIXED_CASE_ADDR.lower(), "arbitrum")

    def test_get_or_create_address_writes_and_reads_chain_identity(self, em_db):
        em_db.execute.return_value = 1
        em_db.fetch_one.return_value = {
            "address": MIXED_CASE_ADDR.lower(),
            "chain": "polygon",
        }

        address = entity_manager.EntityManager().get_or_create_address(
            MIXED_CASE_ADDR, chain="Polygon"
        )

        assert address.chain == "polygon"
        insert_sql, insert_params = em_db.execute.call_args_list[0].args
        assert "ON CONFLICT (chain, address)" in insert_sql
        assert insert_params == (MIXED_CASE_ADDR.lower(), "polygon", "dune")
        assert "chain = %s" in em_db.fetch_one.call_args.args[0]
        assert em_db.fetch_one.call_args.args[1] == (
            MIXED_CASE_ADDR.lower(),
            "polygon",
        )
