# Current State — September 30, 2026

## Just completed
- Watchlist system (watchlist.py singleton, watchlist.json, signal_engine
  floor score 75, chain_monitor hot-reload every 30 blocks, Flask CRUD API,
  WatchButton.jsx in SignalsTab, Watch + Label in TraceGraph context menu)
- 552 Python tests and 135 frontend tests passing; Vite production build succeeds
- Graph enhancements: right-click menu, edge labels, category filters,
  node tooltips, risk indicators — all already built before this session

## Current priority
The scope audit and live PostgreSQL reconciliation are complete. Canonical
contracts are documented in `CANONICAL_CONTRACTS.md`, implemented additively
in `core/contracts.py`, and now exposed by investigation summaries and
multi-hop trace results without removing legacy dashboard fields. The next
priority is completing provenance-aware review and testing for the optional
web-intelligence workflow. The additive migration
`db/migrations/001_canonical_evidence.sql` and
`db/migrations/002_evidence_reviews.sql` are applied to the local database;
the tables currently exist with no records until an investigation or analyst
review writes to them. `core/evidence.py` provides result-linked, append-only
persistence and analyst dispositions.

The first bounded web-intelligence service is now available in
`core/web_intelligence.py`. It supports exact-address searches, result
deduplication, explicit provider failure states, and persistence of public
mentions as `reported` evidence. It is not yet enabled by default in the
investigation CLI and does not perform identity confirmation.

The service is now reachable from the Investigate UI through the explicit
`RESEARCH PUBLIC MENTIONS` action and the
`POST /api/investigate/web-intelligence` route. It remains opt-in and displays
provider status and source links without changing labels or entity identity.
Search results now include a deterministic citation-backed summary with
`reported` claim status. Optional model-assisted excerpt selection is disabled
by default and only permits exact quotes from persisted snippets with valid
evidence IDs; excerpts remain `reported` and require analyst review. Fresh
mentions are cached in PostgreSQL for six hours, with non-matching result text
clearly flagged as an unverified query match. The UI can append relevant,
not-relevant, and follow-up dispositions; these do not change identity labels.
Model assistance is limited to exact excerpt selection; contradiction
resolution, full-page retrieval, and paraphrased claim summaries remain future
work. A real provider search has not been exercised because provider
Tavily's POST REST adapter is now the default, with keyless Search mode when
`WEB_SEARCH_API_KEY` is unset. A live, generic non-wallet keyless request
returned HTTP 200 and the expected result shape; no wallet address has been
sent to the provider. An API key can be added locally for authenticated quota.

Historical “remaining” items from earlier sessions are not authoritative
without verification against the current code and product roadmap.

## Test count: 552 Python + 135 frontend
## Build: `cd dashboard/frontend && npm run build` (NOT react-scripts)
## DB: UNIQUE(tx_hash) on signal_events
