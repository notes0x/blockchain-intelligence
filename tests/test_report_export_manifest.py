import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from wallet_investigator import ReportExporter


def test_export_manifest_records_pdf_digest_and_chain_aware_identity(tmp_path):
    exporter = ReportExporter(str(tmp_path))
    artifact = tmp_path / "investigation.pdf"
    artifact.write_bytes(b"synthetic pdf bytes")

    manifest_path = exporter._write_export_manifest(
        str(artifact),
        "investigation_pdf",
        "Ethereum",
        "0xAbCd",
    )

    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 1
    assert manifest["manifest_type"] == "local_export_digest"
    assert manifest["report_type"] == "investigation_pdf"
    assert manifest["subject"] == {"chain": "ethereum", "address": "0xabcd"}
    assert manifest["artifact"] == {
        "filename": "investigation.pdf",
        "size_bytes": len(b"synthetic pdf bytes"),
        "hash_algorithm": "sha256",
        "sha256": hashlib.sha256(b"synthetic pdf bytes").hexdigest(),
    }
    assert "unsigned" in " ".join(manifest["limitations"]).lower()


def test_export_manifest_fails_explicitly_when_artifact_is_missing(tmp_path):
    exporter = ReportExporter(str(tmp_path))

    with pytest.raises(FileNotFoundError):
        exporter._write_export_manifest(
            str(tmp_path / "missing.pdf"),
            "trace_pdf",
            "ethereum",
            "0x" + "a" * 40,
        )

    assert not (tmp_path / "missing.pdf.manifest.json").exists()


def test_manifest_verification_accepts_matching_artifact_and_flags_tampering(tmp_path):
    exporter = ReportExporter(str(tmp_path))
    artifact = tmp_path / "trace.pdf"
    artifact.write_bytes(b"original report")
    manifest_path = exporter._write_export_manifest(
        str(artifact),
        "trace_pdf",
        "ethereum",
        "0x" + "b" * 40,
    )

    assert ReportExporter.verify_export_manifest(manifest_path)["status"] == "verified"

    artifact.write_bytes(b"modified report")
    result = ReportExporter.verify_export_manifest(manifest_path)
    assert result["status"] == "mismatch"
    assert result["digest_matches"] is False
    assert result["size_matches"] is True


def test_manifest_verification_rejects_artifact_path_traversal(tmp_path):
    manifest_path = tmp_path / "tampered.pdf.manifest.json"
    manifest = {
        "manifest_version": 1,
        "manifest_type": "local_export_digest",
        "artifact": {
            "filename": "../outside.pdf",
            "size_bytes": 0,
            "hash_algorithm": "sha256",
            "sha256": "0" * 64,
        },
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid artifact entry"):
        ReportExporter.verify_export_manifest(str(manifest_path))


@pytest.mark.parametrize("report_kind", ["investigation", "trace"])
def test_pdf_export_writes_digest_manifest(tmp_path, report_kind):
    exporter = ReportExporter(str(tmp_path))
    address = "0x" + "a" * 40
    chain_cfg = {"native_token": "ETH", "explorer_name": "Etherscan"}

    if report_kind == "investigation":
        report = {
            "address": address,
            "chain": "ethereum",
            "identity": {},
            "risk_flags": [],
            "balance_sheet": {},
            "counterparties": pd.DataFrame(),
            "time_series": pd.DataFrame(),
            "bridge_events": pd.DataFrame(),
            "raw_data": {},
        }
        pdf_path = exporter.export_investigation(report, chain_cfg)
    else:
        result = {
            "seed": address,
            "chain": "ethereum",
            "direction": "forward",
            "summary": {},
            "hops": pd.DataFrame(),
            "bridge_events": pd.DataFrame(),
        }
        pdf_path = exporter.export_trace(result, chain_cfg)

    assert pdf_path
    manifest = json.loads(
        Path(f"{pdf_path}.manifest.json").read_text(encoding="utf-8")
    )
    pdf_bytes = Path(pdf_path).read_bytes()
    assert manifest["artifact"]["size_bytes"] == len(pdf_bytes)
    assert manifest["artifact"]["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    assert manifest["subject"] == {"chain": "ethereum", "address": address}


def test_investigation_export_reports_manifest_write_failure(tmp_path, monkeypatch, capsys):
    exporter = ReportExporter(str(tmp_path))

    def fail_manifest(*args, **kwargs):
        raise OSError("manifest storage unavailable")

    monkeypatch.setattr(exporter, "_write_export_manifest", fail_manifest)
    report = {
        "address": "0x" + "a" * 40,
        "chain": "ethereum",
        "identity": {},
        "risk_flags": [],
        "balance_sheet": {},
        "counterparties": pd.DataFrame(),
        "time_series": pd.DataFrame(),
        "bridge_events": pd.DataFrame(),
        "raw_data": {},
    }

    assert exporter.export_investigation(
        report,
        {"native_token": "ETH", "explorer_name": "Etherscan"},
    ) == ""
    assert "PDF export (investigation) failed: manifest storage unavailable" in (
        capsys.readouterr().out
    )
