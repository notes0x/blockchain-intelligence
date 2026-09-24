# Current State — September 24, 2026

## Just completed
- Watchlist system (watchlist.py singleton, watchlist.json, signal_engine
  floor score 75, chain_monitor hot-reload every 30 blocks, Flask CRUD API,
  WatchButton.jsx in SignalsTab, Watch + Label in TraceGraph context menu)
- 510 Python tests and 131 frontend tests passing in the available test environments
- Graph enhancements: right-click menu, edge labels, category filters,
  node tooltips, risk indicators — all already built before this session

## Current priority
The next priority is the scope-audit follow-up documented in
`SCOPE_AUDIT.md`: reconcile the live PostgreSQL database with both schema
files, define canonical evidence/entity/investigation contracts, and review
consolidation or deprecation proposals before adding more features.

Historical “remaining” items from earlier sessions are not authoritative
without verification against the current code and product roadmap.

## Test count: 510 Python + 131 frontend
## Build: `cd dashboard/frontend && npm run build` (NOT react-scripts)
## DB: UNIQUE(tx_hash) on signal_events
