# Current State — June 20, 2026

## Just completed
- Watchlist system (watchlist.py singleton, watchlist.json, signal_engine
  floor score 75, chain_monitor hot-reload every 30 blocks, Flask CRUD API,
  WatchButton.jsx in SignalsTab, Watch + Label in TraceGraph context menu)
- 291 tests passing
- Graph enhancements: right-click menu, edge labels, category filters,
  node tooltips, risk indicators — all already built before this session

## Remaining (small)
1. Velocity zero-ETH noise filter
   Add --velocity-min-eth flag to chain_monitor.py (default 0.1 ETH)
   Suppresses velocity alerts where eth_in_window < threshold
   Reduces alert volume ~75%

2. GET /api/addresses/<address> endpoint
   GraphLabelForm pre-fill currently fails silently (no read endpoint)
   Add GET route to app.py returning {label, category, best_label_source}

3. Tron coverage — deliberately deferred

## Test count: 291
## Build: npx vite build (NOT react-scripts)
## DB: UNIQUE(tx_hash) on signal_events
