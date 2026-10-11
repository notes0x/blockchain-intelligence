# Canonical Intelligence Contracts

This document defines the shared contracts that the backend, CLI, dashboard,
database, reports, and future web-intelligence enrichment must use.

Read this together with:

- [PRODUCT_ROADMAP.md](./PRODUCT_ROADMAP.md)
- [INVESTIGATION_OUTPUT_SPEC.md](./INVESTIGATION_OUTPUT_SPEC.md)
- [SCOPE_AUDIT.md](./SCOPE_AUDIT.md)

The purpose is to prevent the system from producing different meanings for the
same address, label, investigation, trace, score, or failure depending on
which surface generated it.

This is a target contract. Existing code may temporarily adapt into it, but
new code should not introduce another competing shape.

---

## 1. Contract rules

Every material result must be:

1. chain-aware;
2. address-normalized;
3. timestamped;
4. source-aware;
5. confidence-aware;
6. explicit about missing, stale, or failed data;
7. distinguishable as observed fact, derived result, or analyst decision;
8. serializable to JSON without losing meaning;
9. reproducible from recorded inputs where practical.

The system must not use:

- a bare address without chain context as a durable identity;
- a label without source and confidence;
- a risk score without factors;
- an inferred relationship presented as a transaction fact;
- an empty list to represent an unavailable provider;
- an LLM statement without supporting evidence references.

---

## 2. Canonical address identity

### 2.1 Address reference

Every address reference should use this shape:

```json
{
  "chain": "ethereum",
  "address": "0xabc...",
  "checksum_address": "0xAbC...",
  "address_type": "unknown",
  "display": "0xabc...123"
}
```

Rules:

- `chain` is required.
- `address` is lowercase and is the canonical lookup key.
- `checksum_address` is optional display metadata.
- `address_type` is descriptive, not an identity claim.
- `display` is presentation-only.
- For EVM chains, the same hex address on different chains is not the same
  durable address record.

### 2.2 Address types

Use a controlled vocabulary:

- `unknown`
- `eoa`
- `contract`
- `hot_wallet`
- `deposit_wallet`
- `cold_storage`
- `multisig`
- `exchange`
- `protocol`
- `bridge`
- `mixer`

An address may have historical or source-specific types. The current best type
must not erase those observations.

---

## 3. Canonical evidence reference

Every material fact, label, score factor, and generated claim should be
traceable to one or more evidence references.

```json
{
  "evidence_id": "ev_01J...",
  "evidence_type": "transaction",
  "chain": "ethereum",
  "address": "0xabc...",
  "tx_hash": "0x...",
  "source": "etherscan",
  "source_url": "https://etherscan.io/tx/0x...",
  "observed_at": "2026-09-24T18:00:00Z",
  "retrieved_at": "2026-09-24T18:10:00Z",
  "freshness": "current",
  "content_hash": null,
  "extraction_method": "api",
  "status": "verified",
  "notes": null
}
```

### 3.1 Evidence types

- `transaction`
- `contract_call`
- `label`
- `entity_record`
- `sanctions_record`
- `price_observation`
- `web_mention`
- `analyst_decision`
- `derived_observation`
- `report_snapshot`

### 3.2 Evidence status

- `verified`: source was retrieved and parsed successfully;
- `reported`: source makes a claim that has not independently been verified;
- `derived`: system calculated it from verified inputs;
- `analyst_confirmed`: an analyst accepted the conclusion;
- `analyst_rejected`: an analyst rejected the conclusion;
- `stale`: previously retrieved but outside its freshness policy;
- `unavailable`: provider could not be reached or authenticated;
- `contradicted`: material evidence conflicts with this record.

`reported` must never be displayed as equivalent to `verified`.

### 3.3 Evidence source requirements

The source field must identify the provider or actor:

- `rpc`
- `etherscan`
- `dune`
- `arkham`
- `ofac`
- `defillama`
- `web_search`
- `news`
- `social`
- `investigator`
- `system_rule`
- `analyst`

---

## 4. Canonical label and entity resolution

### 4.1 Label observation

A source-specific label is an observation:

```json
{
  "chain": "ethereum",
  "address": "0xabc...",
  "label": "Binance",
  "category": "exchange",
  "source": "arkham",
  "source_url": null,
  "confidence": 0.91,
  "status": "reported",
  "observed_at": "2026-09-24T18:00:00Z",
  "evidence_ids": ["ev_01J..."]
}
```

Labels must be append-only observations or explicitly superseded. Updating the
current best label must not destroy the underlying source history.

### 4.2 Entity hypothesis

An entity relationship is a hypothesis until confirmed:

```json
{
  "entity_id": 12,
  "entity_name": "Example Institution",
  "entity_type": "institution",
  "address_ref": {
    "chain": "ethereum",
    "address": "0xabc..."
  },
  "relationship": "possibly_controlled_by",
  "confidence": 0.76,
  "status": "proposed",
  "reason_codes": [
    "multiple_source_agreement",
    "repeated_operational_overlap"
  ],
  "evidence_ids": ["ev_01J...", "ev_01K..."],
  "analyst_decision": null
}
```

Controlled relationship statuses:

- `proposed`
- `confirmed`
- `rejected`
- `superseded`
- `unresolved`

The system must not automatically merge entities because two addresses share a
counterparty, timing pattern, or low-quality public mention.

### 4.3 Confidence interpretation

Confidence is not probability unless explicitly calibrated. Until calibration
exists, display it as an evidence-strength score:

- `0.00–0.24`: weak;
- `0.25–0.49`: low;
- `0.50–0.74`: medium;
- `0.75–0.89`: strong;
- `0.90–1.00`: very strong.

Identity confidence should increase only through documented reason codes and
independent evidence. Duplicated copies of one source count once.

---

## 5. Canonical transaction observation

```json
{
  "chain": "ethereum",
  "tx_hash": "0x...",
  "block_number": 21000000,
  "block_time": "2026-09-24T18:00:00Z",
  "from": {
    "chain": "ethereum",
    "address": "0xaaa..."
  },
  "to": {
    "chain": "ethereum",
    "address": "0xbbb..."
  },
  "asset": {
    "symbol": "ETH",
    "contract_address": null,
    "amount": "2500.0",
    "decimals": 18
  },
  "value_usd": {
    "amount": 6500000,
    "price": 2600,
    "source": "defillama",
    "observed_at": "2026-09-24T18:00:00Z",
    "status": "verified"
  },
  "direction": "out",
  "evidence_ids": ["ev_01J..."]
}
```

Amounts should preserve exact source precision where possible. Formatted
strings belong in presentation layers, not canonical storage.

---

## 6. Canonical investigation result

Every completed investigation should return a versioned envelope:

```json
{
  "schema_version": "1.0",
  "result_type": "wallet_investigation",
  "result_id": "investigation_01J...",
  "status": "completed",
  "generated_at": "2026-09-24T18:10:00Z",
  "request": {
    "chain": "ethereum",
    "address": "0xabc...",
    "enrich_usd": true,
    "web_enrichment": "not_requested"
  },
  "subject": {
    "chain": "ethereum",
    "address": "0xabc..."
  },
  "identity": {},
  "activity": {},
  "volume": {},
  "counterparties": {},
  "risk": {},
  "web_intelligence": {},
  "graph": {},
  "evidence": {},
  "warnings": [],
  "errors": []
}
```

### 6.1 Investigation status

- `completed`: requested collection completed sufficiently;
- `completed_with_warnings`: result is usable but one or more sources failed,
  were stale, or were incomplete;
- `partial`: some core collection failed;
- `failed`: no reliable investigation result was produced;
- `cancelled`: operator cancelled the job.

### 6.2 Required investigation sections

The envelope should contain:

- identity observations and entity hypotheses;
- activity period;
- native and token volume;
- balances and positions where supported;
- counterparties;
- risk factors;
- sanctions status;
- graph statistics and export references;
- web intelligence status and claims;
- evidence references;
- warnings and failures.

### 6.3 Native ETH balance-sheet section

The investigation's `balance_sheet` section is additive and must retain legacy
fields while exposing:

```json
{
  "status": "partial",
  "reconciliation_status": "partial",
  "coverage": {
    "start_block": 0,
    "end_block": 21000000,
    "opening_balance_block": null,
    "balance_snapshot_block": 21000000
  },
  "completeness": {
    "normal_transactions": {},
    "internal_transactions": {},
    "history_status": "partial"
  },
  "provenance": {
    "source": "etherscan + rpc",
    "retrieved_at": "2026-09-24T18:10:00Z"
  },
  "known_destination_share_pct": null,
  "to_known_high_risk": 0,
  "recipient_addresses_total": 0,
  "labeled_recipient_addresses": 0,
  "recipient_label_coverage_pct": null,
  "recipient_label_coverage_basis": "Unique nonzero successful native-ETH destinations in fetched history.",
  "reconciliation_residual_wei": null,
  "residual_scope_note": "...",
  "asset_scope_note": "..."
}
```

Coverage records the requested history range and actual balance snapshot
blocks. Completeness is distinct from provider status: a successfully parsed
but capped history is still partial. Provenance records source and retrieval
time. A missing or failed balance remains unavailable, never zero. A result is
`reconciled` only with complete normal and internal history, opening and
closing snapshots pinned to the history boundaries, and zero residual;
otherwise it is `partial` or `unavailable`. Preserve exact wei strings in
structured output alongside presentation-layer ETH values.

`known_destination_share_pct` is the share of outgoing native ETH sent to
recognized CEX/protocol categories, not a reconciliation metric. Labeled
high-risk destinations are reported separately from truly unknown
destinations. Recipient label coverage counts unique nonzero successful
native-ETH destinations found in the fetched history; partial collection must
not be presented as complete coverage. Existing `accounted_pct` and
`unaccounted` fields remain compatibility aliases. Residual documentation
must state that unobserved sources can include validator withdrawals, block
rewards, and self-destruct payouts; this calculation does not query those
sources. WETH wrap/unwrap is native ETH sent to or received from the WETH
contract only; no ERC-20 ledger is implied.

---

## 7. Canonical multi-hop trace result

```json
{
  "schema_version": "1.0",
  "result_type": "multi_hop_trace",
  "result_id": "trace_01J...",
  "status": "completed_with_warnings",
  "generated_at": "2026-09-24T18:20:00Z",
  "request": {
    "chain": "ethereum",
    "seed_address": "0xabc...",
    "direction": "forward",
    "max_depth": 3,
    "min_eth": 0.1,
    "min_usd": 10000
  },
  "nodes": [],
  "edges": [],
  "paths": [],
  "clusters": [],
  "exposures": [],
  "summary": {},
  "token_triage": {
    "status": "available",
    "coverage_status": "pagination_exhausted_provider_unverified",
    "transfer_event_count": 0,
    "positions": [],
    "balance_queries": {},
    "price_states": {},
    "fetch_scope": {},
    "fetches": [{
      "address": "0xabc...",
      "transaction_type": "erc20",
      "records_returned": 0,
      "status": "returned_below_local_limit_provider_completeness_unverified"
    }]
  },
  "warnings": [],
  "errors": []
}
```

`token_triage.status` is `available`, `disabled`, or `unavailable`; `available`
requires at least one successful ERC-20 history fetch. A missing fetch or
artifact must not be represented as an available empty result.
`coverage_status` and per-address/type `fetches` keep range/cap state distinct
from unverified provider completeness. Positions are scoped by chain, wallet,
and token contract. They retain raw integer balances/net flows, display units,
price source/status/retrieval time, balance source/tag/retrieval time,
candidate/exclusion reasons, and fetch block scope. The legacy trace nodes,
edges, and summary fields remain unchanged.

### 7.1 Trace node

Each node must include:

- canonical address reference;
- hop depth;
- parent address where applicable;
- classification;
- label observations;
- entity hypothesis;
- in/out totals;
- transaction count;
- cluster reference;
- sanctions/risk status;
- whether expansion was attempted;
- expansion status;
- halt reason;
- evidence references.

### 7.2 Trace edge

Each edge must include:

- source and destination address references;
- asset and amount;
- USD value and price provenance where available;
- transaction count;
- transaction hashes;
- first and last observed time;
- direction;
- edge classification;
- confidence;
- evidence references.

### 7.3 Expansion status and halt reasons

Controlled expansion statuses:

- `expanded`
- `halted`
- `skipped`
- `failed`

Controlled halt reasons:

- `known_exchange`
- `known_bridge`
- `known_mixer`
- `known_protocol`
- `high_volume_infrastructure`
- `high_volume_wallet`
- `below_threshold`
- `already_visited`
- `max_depth`
- `max_nodes`
- `provider_unavailable`
- `invalid_address`

The trace must show these reasons to prevent analysts interpreting a halt as
missing data.

---

## 8. Canonical confidence, severity, and score

These concepts must remain separate:

### Confidence

How strongly the available evidence supports a claim.

### Severity

How consequential the event would be if the interpretation is correct.

### Score

A ranking value used to prioritize analyst attention.

A high score must not imply high identity confidence. A severe event with weak
identity evidence should remain severe but explicitly uncertain.

Every score should include:

```json
{
  "score": 78,
  "severity": "high",
  "confidence": 0.62,
  "factors": [
    {
      "code": "rapid_pass_through",
      "points": 35,
      "evidence_ids": ["ev_01J..."]
    }
  ],
  "calibration_status": "heuristic"
}
```

---

## 9. Canonical provider and failure state

Every provider-backed section should expose:

```json
{
  "status": "available",
  "provider": "etherscan",
  "retrieved_at": "2026-09-24T18:10:00Z",
  "fresh_until": null,
  "records": [],
  "warnings": [],
  "error": null
}
```

Allowed statuses:

- `available`
- `empty`
- `stale`
- `unavailable`
- `not_configured`
- `rate_limited`
- `invalid_request`
- `failed`
- `not_requested`

An unavailable provider must not be represented as `empty`.

---

## 10. Canonical web-intelligence result

```json
{
  "status": "available",
  "requested_at": "2026-09-24T18:30:00Z",
  "completed_at": "2026-09-24T18:30:08Z",
  "query_set_hash": "sha256:...",
  "mentions": [],
  "claims": [],
  "contradictions": [],
  "summary": {
    "text": null,
    "model": null,
    "prompt_hash": null,
    "evidence_ids": []
  }
}
```

Every mention must retain:

- URL;
- domain;
- title;
- excerpt;
- source type;
- publication date where known;
- retrieval time;
- deduplication hash;
- source reliability category;
- evidence status.

Every LLM claim must retain:

- claim text;
- supporting evidence IDs;
- whether it is a source allegation or verified fact;
- confidence;
- contradiction references.

---

## 11. Canonical warnings and errors

Warnings are non-fatal conditions:

```json
{
  "code": "PRICE_LOOKUP_UNAVAILABLE",
  "component": "usd_enrichment",
  "message": "Historical price was unavailable; USD threshold fallback was used.",
  "severity": "warning",
  "evidence_ids": []
}
```

Errors are conditions that prevent a requested section from being trusted:

```json
{
  "code": "EXPLORER_REQUEST_FAILED",
  "component": "normal_transactions",
  "message": "The explorer provider failed after retries.",
  "severity": "error",
  "retryable": true,
  "provider": "etherscan"
}
```

Errors must not be swallowed or converted into successful empty results.

---

## 12. Persistence mapping

The target mapping is:

| Contract | Durable storage |
|---|---|
| Address reference | `addresses` with chain-safe key |
| Entity hypothesis | `entities` plus relationship/history table |
| Label observation | `address_labels` |
| Evidence reference | New evidence/provenance tables |
| Investigation envelope | Report snapshot/artifact storage |
| Trace envelope | Trace snapshot/artifact storage |
| Signal score/factors | `signal_events` plus structured factor data |
| Web mention | New web-mention table |
| Web claim | New web-claim/provenance table |
| Analyst decision | Case artifact or dedicated decision table |

The existing tables should be extended or migrated deliberately. Do not
silently overload unrelated columns to store provenance.

---

## 13. Compatibility and migration rules

1. Existing CLI/report fields may be adapted into the envelope.
2. Existing dashboard consumers should receive a compatibility layer while
   migrating to the envelope.
3. JSON output must include `schema_version`.
4. New fields should be additive before old fields are removed.
5. Database migrations must be idempotent and recorded.
6. Existing runtime history must not be deleted during migration.
7. Constraints observed in the live database must be represented in the
   repository schema or an explicit migration.
8. Empty tables must not be removed until code usage and migration impact are
   reviewed.

---

## 14. Implementation sequence

1. Add shared Python dataclasses or typed builders for the envelopes.
2. Add serialization tests for investigation, trace, provider, evidence, and
   error states.
3. Adapt current investigation summary output.
4. Adapt current trace result output.
5. Add provenance/evidence persistence.
6. Add entity and label decision history.
7. Add web mentions and grounded claims.
8. Migrate dashboard consumers.
9. Reconcile and version database schemas.
10. Deprecate duplicate result shapes only after consumers migrate.
