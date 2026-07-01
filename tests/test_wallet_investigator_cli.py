"""
tests/test_wallet_investigator_cli.py
Unit tests for the --enrich-usd CLI flag parsing in wallet_investigator.py.
"""
from wallet_investigator import _parse_cli_enrich_usd


def test_flag_absent_defaults_to_false():
    argv = ["wallet_investigator.py", "0xabc", "ethereum"]
    assert _parse_cli_enrich_usd(argv) is False


def test_flag_present_returns_true():
    argv = ["wallet_investigator.py", "0xabc", "ethereum", "--enrich-usd"]
    assert _parse_cli_enrich_usd(argv) is True


def test_flag_present_with_other_flags():
    argv = ["wallet_investigator.py", "0xabc", "ethereum", "--export-pdf", "--enrich-usd"]
    assert _parse_cli_enrich_usd(argv) is True
