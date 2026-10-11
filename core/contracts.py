"""Versioned, JSON-safe result contracts shared by system surfaces.

These builders are deliberately small. They establish stable envelopes without
changing the existing investigation or tracing implementations yet.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional
import json


CONTRACT_VERSION = "1.0"


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_value(v) for v in value]
    return value


@dataclass(frozen=True)
class AddressRef:
    chain: str
    address: str
    checksum_address: Optional[str] = None
    address_type: str = "unknown"
    display: Optional[str] = None

    def __post_init__(self):
        object.__setattr__(self, "chain", self.chain.strip().lower())
        object.__setattr__(self, "address", self.address.strip().lower())

    def to_dict(self) -> dict:
        return _json_value(asdict(self))


@dataclass(frozen=True)
class EvidenceRef:
    evidence_id: str
    evidence_type: str
    source: str
    status: str
    chain: Optional[str] = None
    address: Optional[str] = None
    tx_hash: Optional[str] = None
    source_url: Optional[str] = None
    observed_at: Optional[datetime] = None
    retrieved_at: Optional[datetime] = None
    freshness: Optional[str] = None
    content_hash: Optional[str] = None
    extraction_method: Optional[str] = None
    notes: Optional[str] = None

    def to_dict(self) -> dict:
        return _json_value(asdict(self))


@dataclass(frozen=True)
class ProviderState:
    status: str
    provider: str
    records: list = field(default_factory=list)
    retrieved_at: Optional[datetime] = None
    fresh_until: Optional[datetime] = None
    warnings: list = field(default_factory=list)
    error: Optional[dict] = None
    source: Optional[str] = None
    start_block: Optional[int] = None
    end_block: Optional[int] = None
    record_count: Optional[int] = None
    completeness: Optional[str] = None
    provider_completeness_verified: Optional[bool] = None

    def to_dict(self) -> dict:
        return _json_value(asdict(self))


@dataclass(frozen=True)
class BalanceSheetMetadata:
    status: str
    reconciliation_status: str
    coverage: dict = field(default_factory=dict)
    completeness: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    residual_scope_note: Optional[str] = None
    asset_scope_note: Optional[str] = None

    def to_dict(self) -> dict:
        return _json_value(asdict(self))


@dataclass(frozen=True)
class ContractMessage:
    code: str
    component: str
    message: str
    severity: str = "warning"
    provider: Optional[str] = None
    retryable: Optional[bool] = None
    evidence_ids: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return _json_value(asdict(self))


@dataclass
class ResultEnvelope:
    result_type: str
    result_id: str
    status: str
    generated_at: datetime
    request: dict
    payload: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    schema_version: str = CONTRACT_VERSION

    def to_dict(self) -> dict:
        result = {
            "schema_version": self.schema_version,
            "result_type": self.result_type,
            "result_id": self.result_id,
            "status": self.status,
            "generated_at": self.generated_at,
            "request": self.request,
            **self.payload,
            "warnings": self.warnings,
            "errors": self.errors,
        }
        return _json_value(result)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"), sort_keys=True)


def investigation_envelope(
    result_id: str,
    status: str,
    request: dict,
    *,
    generated_at: Optional[datetime] = None,
    payload: Optional[dict] = None,
    warnings: Optional[list] = None,
    errors: Optional[list] = None,
) -> ResultEnvelope:
    return ResultEnvelope(
        result_type="wallet_investigation",
        result_id=result_id,
        status=status,
        generated_at=generated_at or datetime.now(timezone.utc),
        request=request,
        payload=payload or {},
        warnings=warnings or [],
        errors=errors or [],
    )


def trace_envelope(
    result_id: str,
    status: str,
    request: dict,
    *,
    generated_at: Optional[datetime] = None,
    nodes: Optional[list] = None,
    edges: Optional[list] = None,
    paths: Optional[list] = None,
    clusters: Optional[list] = None,
    exposures: Optional[list] = None,
    summary: Optional[dict] = None,
    token_triage: Optional[dict] = None,
    warnings: Optional[list] = None,
    errors: Optional[list] = None,
) -> ResultEnvelope:
    return ResultEnvelope(
        result_type="multi_hop_trace",
        result_id=result_id,
        status=status,
        generated_at=generated_at or datetime.now(timezone.utc),
        request=request,
        payload={
            "nodes": nodes or [],
            "edges": edges or [],
            "paths": paths or [],
            "clusters": clusters or [],
            "exposures": exposures or [],
            "summary": summary or {},
            "token_triage": token_triage,
        },
        warnings=warnings or [],
        errors=errors or [],
    )
