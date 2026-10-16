# Investigation and Multi-Hop Output Specification

## Purpose

This document defines what the system should do and return after a successful
wallet investigation and multi-hop trace.

It is a reference specification for product planning, implementation, testing,
dashboard design, report generation, and coding-agent work. Read it together
with [PRODUCT_ROADMAP.md](./PRODUCT_ROADMAP.md).

The target outcome is an **evidence-backed investigation package**, not merely
a transaction list, graph, or generated paragraph.

---

## 1. Target workflow

For an address submitted to the system:

```text
Address submitted
  ↓
Validate and normalize address
  ↓
Wallet investigation
  ↓
Multi-hop tracing
  ↓
Entity and cluster resolution
  ↓
Risk and exposure analysis
  ↓
On-demand web intelligence search
  ↓
Evidence reconciliation
  ↓
Analyst-ready investigation package
```

The final result must provide both:

- structured machine-readable data; and
- a clear human-readable assessment.

The system must separate:

- facts directly proven by transactions or source records;
- supported interpretations;
- hypotheses;
- unresolved questions;
- contradictory evidence.

---

## 2. What happens during a successful investigation

The system should:

1. Validate and normalize the address.
2. Collect normal transactions, internal transactions, and token transfers.
3. Identify balance, contract status, ENS name, labels, and activity period.
4. Find major funders, recipients, and recurring counterparties.
5. Detect behavioral patterns.
6. Run sanctions and high-risk checks.
7. Build a transaction graph.
8. Trace meaningful funds forward and/or backward.
9. Identify exchanges, bridges, mixers, DeFi protocols, and intermediaries.
10. Group potentially related addresses into clusters.
11. Search approved public sources for prior address mentions.
12. Compare external claims with on-chain evidence.
13. Assign confidence and identify contradictions.
14. Produce reports, graphs, structured data, and analyst review tasks.

The system should not overstate a result. For example, it should distinguish:

> “This address interacted with a Binance-labelled address.”

from:

> “This address is controlled by Binance.”

The first may be transactionally observable. The second requires attribution
evidence and an appropriate confidence level.

---

## 3. Wallet investigation outputs

### 3.1 Executive intelligence summary

Every successful investigation should provide:

- address;
- chain;
- current balance;
- wallet or contract classification;
- best-known entity or label;
- identity confidence;
- first and last observed activity;
- main counterparties;
- main protocols and exchanges;
- risk level;
- sanctions result;
- key findings;
- important uncertainty and contradictions.

Example:

```text
Investigation Summary

Address: 0xABC...123
Chain: Ethereum
Classification: Likely institutional wallet
Best label: Unknown institutional wallet
Identity confidence: 0.76

Activity:
- First seen: 2024-02-18
- Last active: 2026-09-24
- Active days: 143

Volume:
- Received: 18,420 ETH
- Sent: 17,960 ETH
- Estimated received value: $48.2M
- Estimated sent value: $47.5M

Main counterparties:
- Binance-labelled wallet: 6,200 ETH
- Wallet cluster C-014: 4,810 ETH
- Known bridge contract: 2,100 ETH

Risk:
- No direct sanctions hit
- Indirect mixer exposure: 3.4%
- Bridge exposure: High
- Rapid pass-through behavior: Detected

Identity confidence:
- Supported by repeated funding relationship
- Supported by two independent public references
- Not analyst-confirmed
```

### 3.2 Structured JSON result

The structured result should be suitable for:

- dashboard display;
- future investigations;
- case files;
- API consumers;
- comparisons;
- regression tests;
- report generation.

Illustrative shape:

```json
{
  "address": "0xabc...123",
  "chain": "ethereum",
  "identity": {
    "label": "Unknown institutional wallet",
    "category": "institution",
    "confidence": 0.76,
    "sources": []
  },
  "activity": {
    "first_seen": "...",
    "last_seen": "...",
    "active_days": 143
  },
  "volume": {
    "eth_in": 18420,
    "eth_out": 17960,
    "eth_in_usd": 48200000,
    "eth_out_usd": 47500000
  },
  "risk": {
    "sanctioned": false,
    "flags": [],
    "confidence": 0.81
  },
  "web_evidence": {
    "mentions_found": 4,
    "independent_domains": 3,
    "summary": "...",
    "claims": []
  },
  "graph": {
    "nodes": 87,
    "edges": 214
  }
}
```

The actual schema must remain versioned and backward-compatible where
practical.

### 3.3 Transaction and evidence exports

The system should be able to provide:

- normal transaction CSV;
- internal transaction CSV;
- ERC-20 transfer CSV;
- counterparty data;
- bridge-event CSV;
- risk findings;
- web evidence records;
- source URLs;
- retrieval timestamps;
- evidence hashes where applicable.

### 3.4 Visual transaction graph

The graph should show:

- investigated address;
- funders;
- recipients;
- exchanges;
- protocols;
- bridges;
- mixers;
- related wallet clusters;
- fund direction;
- transaction values;
- temporal relationships;
- risk categories;
- evidence or confidence state.

The graph should distinguish:

- direct transaction evidence;
- inferred cluster relationships;
- external labels;
- analyst annotations;
- high-risk exposure.

### 3.5 Risk and exposure report

The system should provide more than one opaque risk number. It should show:

- overall risk score;
- risk category;
- individual risk factors;
- evidence behind every factor;
- direct sanctioned exposure;
- indirect sanctioned exposure;
- mixer exposure;
- bridge exposure;
- high-risk protocol exposure;
- counterparty concentration;
- rapid movement or pass-through behavior;
- dormancy and reactivation;
- uncertainty level.

Illustrative result:

```text
Risk Assessment

Overall risk: Medium-high
Confidence: 0.84

Contributing factors:
- 8.2% of traced value passed through a mixer-associated cluster
- 3-hop relationship to a sanctioned address
- 71% of incoming value arrived from exchange-labelled wallets
- 62% of funds left the wallet within 20 minutes
- Wallet became active after 214 days of dormancy

Mitigating factors:
- No direct sanctions hit
- No confirmed exploit attribution
- Counterparty relationships are partially explained by known exchange routing
```

### 3.6 External web-intelligence section

When on-demand web enrichment is run, the result should show:

- articles or reports mentioning the address;
- public investigator references;
- security reports;
- exchange warnings;
- scam databases;
- forum or social mentions;
- source dates;
- source domains;
- relevance score;
- source reliability category;
- duplicate or syndicated-source relationships;
- conflicting claims;
- grounded LLM summary with citations.

Illustrative result:

```text
Public Intelligence

4 relevant mentions found across 3 independent domains.

Supported claims:
1. A security research report associated this address with an exploit cluster.
   Confidence: High
   Sources: securityresearch.example/report-123

2. Two public analysts identified the address as part of the same
   operational cluster as 0xDEF...456.
   Confidence: Medium
   Sources: analyst-a.example/post-1
            analyst-b.example/report-9

Conflicting information:
- One low-reliability forum post labels the address as an exchange wallet.
- This is not supported by the on-chain behavior or higher-quality sources.

Analyst decision required:
- Confirm identity
- Reject identity
- Mark as unresolved
```

The LLM summarizes supplied evidence. It must not independently decide that an
address belongs to a person or organization.

### 3.7 Formal reports

A completed investigation should be exportable as a PDF and/or sealed HTML
report containing:

- investigation metadata;
- target address and chain;
- executive summary;
- identity findings;
- transaction statistics;
- counterparties;
- multi-hop paths;
- risk and exposure;
- web evidence;
- graph visualizations;
- transaction tables;
- analyst notes;
- confidence and uncertainty;
- report timestamp;
- integrity hash;
- chain-of-custody information.

The current PDF exporter writes a neighboring `.manifest.json` sidecar with
the PDF's SHA-256 digest, byte size, generation time, report type, and
lowercased chain/address identity. This local digest manifest is unsigned: it
can detect later file changes only when the manifest itself is independently
trusted. It does not prove source authenticity, data completeness, or
chain-of-custody, and it is not a cryptographic seal. Signed manifests,
trusted key management, and sealed HTML remain future work.
`ReportExporter.verify_export_manifest()` checks the recorded size and
SHA-256 digest and rejects artifact paths outside the manifest directory.
Its `verified` status means only that the artifact matches the presented
manifest; it does not authenticate that manifest.

### 3.8 Native ETH balance sheet

The balance sheet describes native-ETH movements in the requested history
window; it is not an ERC-20 ledger. It must expose the following consistently
in CLI text, reports, JSON, and the dashboard:

- `total_received`, `total_outflows`, `fees_paid`, `opening_balance_eth`,
  `current_balance`, and `reconciliation_residual`, retaining exact wei strings
  where available;
- `known_destination_share_pct`, which measures recognized destinations and
  is not a reconciliation percentage; legacy `accounted_pct` and
  `unaccounted` fields remain compatibility aliases;
- a separate high-risk destination total and the number of unique labeled
  recipient addresses versus unique nonzero ETH recipients in the fetched
  history. High-risk destinations are not silently folded into uncategorized
  destinations, and do not count toward the exchange/protocol
  `known_destination_share_pct`;
- `status` and `reconciliation_status` (`reconciled`, `partial`, or
  `unavailable`), along with coverage (`start_block`, `end_block`, and balance
  snapshot blocks), source completeness, and provenance (`source` and retrieval
  time);
- separate opening and closing balance availability. A confirmed zero must
  remain distinct from an unavailable read;
- the USD valuation basis, timestamp, and availability status whenever USD
  values are shown.

`reconciled` is permitted only when the normal and internal history is
complete, opening and closing balances are available at the exact requested
boundary blocks, and the residual is zero. Otherwise show `partial` or
`unavailable` and do not substitute zero for missing values. The diagnostic
residual may include ETH that never appears in `txlist` or `txlistinternal`,
including validator withdrawals, block rewards, and self-destruct payouts;
this workflow does not query those sources. WETH wrapping/unwrapping is shown
only as native ETH sent to or received from the WETH contract. Do not infer an
ERC-20 flow from it or build a token ledger in this section.

---

## 4. Multi-hop trace outputs

A successful trace should answer:

> Where did the money come from, where did it go, and which parts of the route
> are meaningful?

For every relevant hop, return:

- address;
- hop number;
- parent address;
- direction;
- classification;
- label;
- entity;
- amount;
- USD value;
- transaction count;
- first and last transfer;
- cluster ID;
- risk status;
- sanctions proximity;
- expansion status;
- halt reason;
- supporting transaction hashes.

Illustrative result:

```text
Trace Result — Forward

Seed: 0xABC...123

Hop 0:
0xABC...123
- Classification: Unknown wallet
- Amount traced: 2,500 ETH

Hop 1:
0xDEF...456
- Classification: Intermediate wallet
- Received: 2,460 ETH
- 12 transactions
- Cluster: C-014

Hop 2:
0x789...999
- Classification: Bridge contract
- Received: 2,100 ETH
- Expansion halted: Known bridge infrastructure

Hop 2:
0x111...222
- Classification: Exchange deposit wallet
- Received: 340 ETH
- Expansion halted: Known exchange endpoint
```

The trace must explain non-expansion:

```text
Halt reasons:
- Known exchange wallet
- Known bridge contract
- High-volume infrastructure
- Insufficient transaction value
- Duplicate visited address
- Maximum trace depth reached
```

A halt is not a missing result. It is part of the result.

### ERC-20 token triage

When token tracing is enabled, preserve every returned `account/tokentx` event
in the all-transfer evidence CSV, including dust and suspicious metadata. Keep
the candidate-transfer view separate. The structured trace result and
dashboard expose triage status, event count, chain/wallet/contract-scoped
positions, transfer counts, raw and decimal-adjusted net/gross units,
counterparties, current contract-keyed price state, candidate and exclusion
reasons, latest token-balance value/tag/source/retrieval time, and query-budget
counts. A missing artifact is `unavailable`, not an empty token result.
Transfer-derived net units cover only the fetched range and are not an
authoritative balance; current-price USD estimates are not historical
valuations. `tokenbalance` reads use the latest tag and are not pinned to the
trace end block. Stale cached prices are shown as stale but are excluded from
USD valuation and candidate thresholds.

---

## 5. Combined investigation and multi-hop assessment

The most valuable output is a combined interpretation that joins:

- wallet facts;
- meaningful traced routes;
- entity and cluster hypotheses;
- risk and exposure;
- web intelligence;
- uncertainty;
- evidence.

### Example: large exchange withdrawal

Investigation findings:

```text
- Wallet received 5,000 ETH from a Binance-labelled address
- Wallet had been dormant for 180 days
- Wallet has no confirmed owner
- Wallet made 11 transfers within 45 minutes
- Current balance is only 37 ETH
```

Trace findings:

```text
- 3,400 ETH moved to Wallet Cluster C-021
- 1,200 ETH moved through a bridge
- 400 ETH deposited into a Coinbase-labelled wallet
- Funds passed through two newly active intermediary wallets
- One intermediary has a high-risk counterparty relationship
```

External findings:

```text
- One security report mentions a related intermediary address
- Two independent analysts previously connected Cluster C-021
  to a suspected trading operation
- No source directly identifies the original wallet
```

Combined assessment:

```text
Combined Intelligence Assessment

A previously dormant Ethereum wallet received approximately 5,000 ETH
from a Binance-labelled address and distributed almost the entire amount
within 45 minutes.

The funds split into three primary routes:
- approximately 3,400 ETH entered a related wallet cluster;
- approximately 1,200 ETH moved through a known bridge;
- approximately 400 ETH reached a Coinbase-labelled wallet.

The wallet's rapid pass-through behavior and post-dormancy activation
are unusual. External sources associate one downstream cluster with a
suspected trading operation, but no source independently confirms the
identity of the original wallet.

Assessment:
- Activity significance: High
- Identity confidence: Medium
- Risk confidence: Medium-high
- Direct sanctions hit: None
- Interpretation: Significant fund movement requiring analyst review
- Unsupported conclusion avoided: The system does not identify the
  wallet owner as the suspected operation without stronger evidence.
```

Possible grounded draft:

```text
A previously dormant wallet withdrew 5,000 ETH from Binance and moved
almost the entire amount within 45 minutes.

Around 3,400 ETH flowed into a related wallet cluster, while 1,200 ETH
was bridged and 400 ETH reached a Coinbase-labelled wallet.

The wallet's owner has not been confirmed.
```

### Example: exploit-related funds

Investigation findings:

```text
- Address was recently created
- First major inbound transfer was 12M USDC
- Address had no prior meaningful history
- Funds moved through several wallets within minutes
```

Trace findings:

```text
- Funds split across 14 addresses
- 7 addresses belong to one probable cluster
- 2 routes reached bridge contracts
- 1 route reached a mixer-associated address
- 3 routes reached exchange deposit addresses
```

External findings:

```text
- A reputable security report identifies the source transaction as
  associated with an exploit
- The report links related addresses
- Several social posts repeat the same report
- The system treats those copies as one underlying source
```

Combined assessment:

```text
Combined Intelligence Assessment

The address received 12M USDC in a transaction identified by a reputable
security report as associated with an exploit. The funds were rapidly
dispersed across 14 downstream addresses, including a probable
seven-address cluster, two bridge routes, one mixer-associated route, and
three exchange deposit endpoints.

The exploit attribution is supported by:
- the source transaction;
- the security report;
- matching downstream behavior;
- related-address overlap.

Confidence:
- Source transaction relationship: High
- Exploit association: High
- Common control of all downstream addresses: Medium
- Identity of the operator: Unconfirmed
```

### Example: legitimate institutional treasury movement

Investigation findings:

```text
- Wallet has been active for two years
- Activity is consistent and recurring
- Multiple providers identify an institutional label
- Funds move into Aave and Compound
- No rapid dispersal or mixer exposure
```

Trace findings:

```text
- Funds move from an exchange to the wallet
- Wallet deposits collateral into Aave
- Borrowed stablecoins are used for recurring treasury operations
- Funds return through predictable routes
```

External findings:

```text
- Company documentation references the wallet
- A public governance proposal references the address
- Multiple analysts identify the same address
```

Combined assessment:

```text
Combined Intelligence Assessment

This address is highly likely to be an institutional treasury wallet.
Its behavior is consistent with recurring collateral management and
treasury operations rather than rapid fund dispersal.

Identity confidence: High
Behavioral confidence: High
Risk assessment: Low-medium
Primary activity: DeFi treasury management
```

The system must be capable of reducing false suspicion as well as finding risk.

---

## 6. Dashboard expectations

### Investigation view

Show:

- executive summary;
- identity panel;
- confidence and provenance;
- balance and activity;
- risk score and risk factors;
- counterparties;
- web evidence;
- analyst decisions;
- transaction history;
- export controls.

### Trace view

Show:

- interactive graph;
- direction and depth;
- USD filtering;
- entity clustering;
- path highlighting;
- timeline;
- edge-level evidence;
- halt explanations;
- exposure calculations;
- bridge and exchange endpoints.

### Case view

Show:

- saved investigation;
- saved trace;
- evidence attachments;
- notes;
- labels;
- connected cases;
- analyst decisions;
- change timeline;
- sealed report;
- chain-of-custody manifest.

---

## 7. Definition of a successful result

A successful investigation does not merely mean:

- the script exited without an error;
- a graph rendered;
- a report file was created; or
- an LLM generated text.

It means:

1. The address was validated.
2. Data sources were identified.
3. Missing or failed sources were disclosed.
4. On-chain facts were separated from interpretations.
5. Entity claims included confidence and provenance.
6. Multi-hop routes included transaction-level evidence.
7. Infrastructure and routing noise were handled.
8. Risk findings explained their evidence.
9. Web claims cited their sources.
10. Contradictions were surfaced.
11. The output could be reproduced or audited.
12. The final package was useful to an analyst.

The product goal is:

```text
One address in
  ↓
Verified activity
  + meaningful fund flows
  + entity hypotheses
  + external intelligence
  + risk and exposure
  + uncertainty
  + evidence
  + analyst-ready report
```
