# Current State — June 20, 2026

## What was just completed (this session)
- **Watchlist system** — full implementation across all layers:
  - `watchlist.py` — WatchlistManager singleton (thread-safe, mtime hot-reload)
  - `watchlist.json` — shared persistent store (Layer 1 + Layer 2 read from same file)
  - `signal_engine.py` — watchlist floor score (75) + publish threshold bypass (gate=35)
  - `chain_monitor.py` — startup injection + `sync_watchlist()` hot-reload every 30 blocks
  - Flask API — `GET /api/watchlist`, `POST /api/watchlist/add`, `DELETE /api/watchlist/<address>`, `GET /api/watchlist/check/<address>`
  - `WatchButton.jsx` — React toggle component integrated into SignalsTab
  - 14 new tests added (WatchlistManager unit, signal floor, Flask API CRUD)

Previous session completions (carried forward):
- Manual address labelling from dashboard (POST /api/addresses/label, LabelModal, LabelButton in all tabs)
- Signal deduplication: UNIQUE(tx_hash) + ON CONFLICT DO NOTHING in signal_engine.py
- Funder heuristic enrichment (Stage 4) — built and confirmed working
- Related Activity navigation history stack (navHistory, scroll-to-row, highlight animation)
- walletOf() fix: INVESTIGATE button on deposit signals now targets depositing wallet
- receiverCounts keyed on walletOf(signal) — exchange wallets no longer inflate badges
- Triage flag deduplication fix (dict.fromkeys) — scores now bounded 0-100
- ScoreBadge thresholds corrected: 90/60/35/15

## What to build next (in priority order)

1. GRAPH ENHANCEMENTS — new highest priority
   - Right-click context menu on nodes (Investigate, Trace forward/backward, Copy, Label, Watch, Mark suspicious)
   - Edge amount labels (dollar value visible on each edge)
   - Category filter buttons overlaid on graph canvas
   - Node tooltips with full address and entity name
   - Note: "Watch" option in right-click menu should call WatchButton logic directly

2. VELOCITY ZERO-ETH NOISE FILTER
   - --velocity-min-eth flag for chain_monitor.py
   - Default 0.1 ETH minimum to suppress bot/minter alerts
   - Reduces alert volume by ~75%

3. WATCHLIST — OPTIONAL ENHANCEMENTS (post-graph)
   - Telegram notification when a watched address triggers a signal
   - Watchlist management tab in dashboard (table view of all watched addresses)
   - Watch button in Monitor, Triage, and Investigate tabs (currently only in Signals)

## Key addresses labelled in DB (manual/investigator)
- 0x55fe002aeff02f77364de339a1292923a15844b8 — Circle: Hot Wallet
- 0xe725b25cfbb2456fc7efd2cda04267dd2413118f — Circle: Deposit Address (Coinbase)
- 0xb166b43b24c2e42a12b2f788ae0efa536a914530 — Coinbase: Cold Wallet
- 0xea6df897fc8ea83d2b81391abec672ae1cfbae1c — Kraken: Deposit Address
- 0x9430801ebaf509ad49202aabc5f5bc6fd8a3daf8 — Binance Deposit-Address Funder 1
- 0xfef60e31f55f66529c179f3f032939c054d18775 — Unknown $79.2M Coinbase Prime wallet
- 0x4352cc849b33a936ad93bb109afdec1c89653b4f — K3 Capital (lookonchain)
- 0xf42bcfd3dd5fcdd984d24fd2787383195c7f2b51 — Chun Wang (F2Pool) (lookonchain)

## System health
- Tests: 291 passing (python -m pytest tests/ -v)
- Build: npx vite build (NOT react-scripts)
- DB: signal_events has UNIQUE(tx_hash) constraint
- Duplicates: 0 (verified post-cleanup)
- Watchlist: watchlist.json (file-based, not DB — shared by chain_monitor + signal_engine)
- Known issue: duplicate logging (cosmetic, not fixed)
