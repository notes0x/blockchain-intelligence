# Fixes Applied — audit-fixes branch

Branch: `audit-fixes` (do not merge yet — left for review).
All changes are read-verified; no live API spend, no tweet generation, no
non-dry-run pipeline, the live `.env` and DB password were not touched.

## Commits (one finding = one commit)

| # | Commit | Finding | Verification result |
|---|--------|---------|---------------------|
| 1 | `4c67d73` fix: complete requirements.txt with all runtime deps | audit **High #1** | Fresh venv `pip install -r requirements.txt` → exit 0, all imports OK (web3/flask/networkx/numpy/reportlab/psutil/…). sqlalchemy intentionally omitted (raw psycopg2); playwright omitted (no tracked test uses it); pytest/pytest-mock split into `requirements-test.txt`. |
| 2 | `d67f8cc` fix: remove committed DB password from tracked docs | audit **Medium #2** | `git grep 0814` → only coincidental hex substrings inside addresses in `known_labels_supplement.json`; real `.env` intact and `git check-ignore .env` → `.env`. |
| 3 | `e1d3b26` fix: remove wide-open CORS; dashboard is same-origin | audit **Medium #3** | Frontend uses only relative `/api/`; vite proxies `/api`→:5000. Flask test client + live :5001 → `/api/status` 200 with **no** `Access-Control-Allow-Origin`. flask-cors dropped from both requirements files. |
| 4 | `6480316` fix: deduplicate KNOWN_LABELS privacy-protocol entries | audit **Low #4** | AST scan 127→121 keys, **0 duplicated**; `pytest tests/` 184 passed. Kept the descriptive Feature1 labels; 2 unique entries preserved. |
| 5 | `fa04b73` fix: correct duplicate "Binance Hot Wallet 20" label | audit **Low #5** | Looked up both on-chain (Blockscout/OLI tags): `0xf977814e…`="Binance: Hot Wallet 20" (kept), `0x21a31ee1…`="Binance 15" → relabeled "Binance Hot Wallet 15". `grep` shows two distinct labels. |
| 6 | `e7cfae4` fix: eliminate duplicate logging output | audit **Low #6** | Root cause: `entity_manager` calls `logging.basicConfig()` at import before `setup_logging()` adds its handlers. `setup_logging()` now clears root handlers first. `main.py run --dry-run` → every log line appears exactly once (`uniq -c`==1); `signals_created=0`. |
| 7 | `967ca12` fix: standardize Alchemy WSS env var name | audit **Low #7** | Standardized on `ALCHEMY_MAINNET_WSS_URL` (test + chain_monitor agree) and added to `.env.example` (optional, with note). `chain_monitor.py --list-watchset` runs clean. |
| 8 | `bf5e24f` fix: validate address path params, return 400 on malformed | audit **Low #8** | Added `is_valid_eth_address()` (`^0x[0-9a-fA-F]{40}$`) to all **three** address routes (`/api/signals/wallet/<address>`, `…/lifecycle`, `/api/triage/files/<address>`). Test client + live: malformed→400, valid→200 on all three. `/api/files/<path:filepath>` left as-is (filepath, keeps traversal guard). |
| 9 | `c9a4475` fix: idempotent get_or_create_address via ON CONFLICT | audit **Low #9** | Replaced check-then-insert with `INSERT … ON CONFLICT (address) DO NOTHING` (+ same on enrichment_jobs); `rowcount` gates job queueing to preserve behaviour. Used execute()+rowcount, not RETURNING, because `db.fetch_one()` does not commit. `pytest tests/test_entity_manager.py` 23 passed; live `BEGIN…ROLLBACK` → insert=1, re-insert=0, single row, no exception, nothing persisted. |
| 10 | `d4f4e78` chore: remove stray files, ignore lock/run-log dumps | audit **Low #10** | Removed `%1`, stale `.~lock…csv#`, unreferenced `image.png`, and 5 redirected run-log `.txt` dumps. `.gitignore` rules added (scoped so `requirements*.txt` is not ignored). `known_labels_supplement.json` **kept** (live data loaded at import). `main.py stats` runs. |
| — | `5820f98` fix: replace real Alchemy API key with placeholder in .env.example | **new finding (see below)** | `.env.example` had a live Alchemy key as its example value (same class as #2). Placeholdered; real `.env` untouched and gitignored. |

## Total diff stat (`git diff main --stat`, before this file)

```
 %1                                |    0
 .env.example                      |    7 +-
 .gitignore                        |    9 +
 .~lock.output_0x5B3AB1_erc20.csv# |    1 -
 dashboard/app.py                  |   19 +-
 dashboard/requirements.txt        |    1 -
 database_reference_guide.md       |    4 +-
 entity_manager.py                 |   38 +-
 image.png                         |  Bin 204859 -> 0 bytes
 main.py                           |    4 +
 multihop_bwd.txt                  | 2348 -------------------------------------
 multihop_fwd.txt                  |  101 --
 new_trace_forward_d3.txt          |  104 --
 requirements-test.txt             |    5 +
 requirements.txt                  |   20 +-
 runinig.txt                       |  694 -----------
 test_session5_functional.py       |    2 +-
 wallet_investigator.py            |   12 +-
 19 files changed, 86 insertions(+), 3411 deletions(-)
```
(3,411 deletions are almost entirely the removed run-log dumps.)

## Final verification sweep (after all fixes)

- `pytest tests/` → **184 passed** in ~4.6s (unchanged from the audit baseline).
- `python main.py run --dry-run --hours 24` → exit 0, **single-line logs** (no duplicate lines), `signals_created=0`, no exceptions.
- `python chain_monitor.py --list-watchset` → clean (312 addresses).
- Fresh venv from `requirements.txt` → install exit 0, all imports OK; `flask_cors` correctly **not** installed.
- Dashboard (new code on :5001) + Playwright walk of all 5 tabs → all render real data, **zero console errors, zero page errors**; malformed-address routes return 400; no CORS header.

## New findings noticed but NOT fixed (no scope creep)

1. **[HIGH] Secrets are in git history.** The DB password (`0814`) and the Alchemy key were committed before this branch. Placeholdering the working-tree files does not remove them from history — **rotate both credentials** and consider `git filter-repo`/history scrub before the repo is shared publicly. (One Alchemy key was found and placeholdered in commit `5820f98`; I judged a live API key too important to merely note, but the rotation still needs doing by hand.)
2. **[LOW] Other `logging.basicConfig()` calls remain** in `entity_manager.py:13`, `draft_queue.py:18`, `enrichment.py:319`, `tweet_generator.py:199`, and `scripts/seed_*.py`. Only `entity_manager`'s runs on import in the `main.py` path (now neutralized by clearing root handlers). The standalone-script ones are harmless but could be consolidated into a single shared logging-setup helper for consistency.
3. **[LOW] `.env.example` is still missing `DUNE_QUERY_ID_CEX_DEPOSITS`** (present in `.env`, read via `core/config.py`). Noted in the original audit Phase 0; not in the fix list, so left untouched.
4. **[INFO] Enrichment backlog (audit Medium) is operational, not code.** 107 queued jobs since 2026-06-09 — drain via `python main.py enrich` or schedule the worker. No code change made.
