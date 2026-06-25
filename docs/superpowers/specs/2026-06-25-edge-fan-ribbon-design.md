# Edge Fan Ribbon — Design Spec

**Date:** 2026-06-25
**Component:** `dashboard/frontend/src/components/TraceGraph.jsx`
**Status:** Approved for planning

---

## 1. Goal

Multi-transaction edges between the same node pair should render as a **tight,
centered ribbon** that hugs the straight line between the nodes — like the
Breadcrumbs reference — instead of ballooning into wide bowls. Per-strand
amount/date labels collapse to a single aggregate label once a pair has many
transactions, so labels never overlap into an unreadable stack.

## 2. Current problem

In `TraceGraph.jsx` today:
- The fan offset is a **fixed** `MULTI_TX_SPACING = 55px` per strand:
  `curveOffset = (idx − (N−1)/2) · 55`. For 25 txs that spans **1320px**.
- `bezierPath`/`bezierMidpoint` use `totalOffset = baseCurve + curveOffset` with
  `baseCurve = min(edgeLen·0.18, 50)`. This **couples spread (strand separation)
  with depth (bow off the chord)** and the always-positive `baseCurve` skews the
  bundle to one side. Capping spread alone (past attempts) didn't fix depth, so
  the fan still read as a deep one-sided bowl.
- Every strand renders its own amount+date label at its bezier midpoint — fine
  when spread was huge, but unreadable once the ribbon is tight.

## 3. Design A — centered-ribbon geometry (decouple spread from depth)

Replace the coupled `baseCurve + curveOffset` model with a centered ribbon:

- For a pair with **N** strands, strand `i` (0..N−1) gets a perpendicular
  control-point offset:
  `perpᵢ = (i − (N−1)/2) · gap`, where `gap = min(GAP_BASE, SPREAD_MAX / (N−1))`.
- **`SPREAD_MAX = 36px`** — hard cap on total ribbon height regardless of N
  (2 txs or 200 txs, never taller than ~36px); `gap` auto-shrinks as N grows.
- **`GAP_BASE = 12px`** — strand spacing when the pair has few txs.
- The strand's quadratic-bezier **control point = chord-midpoint + unit-normal ·
  `perpᵢ`**. So the middle strand is straight and outer strands bow
  **symmetrically** about the chord → a thin lens hugging the line. Max bow ≈
  `SPREAD_MAX/2 ≈ 18px` (shallow, independent of N).
- **Single edge (N=1):** straight with a tiny constant `6px` bow so it isn't
  dead-flat (and the arrowhead orients along a gentle curve).
- Endpoints continue to clip to the node boundary, preserving the existing
  arrowhead-landing behavior and the rotated-endpoint arrowhead fix.

`bezierPath` and `bezierMidpoint` must use the **same** offset math so labels and
flow dots sit on the strand they belong to.

## 4. Design B — aggregate labels when many

The fan loop already knows each pair's strand count `N`.

- **N ≤ 4 (THRESHOLD):** keep per-strand amount+date labels (current behavior).
- **N ≥ 5:** render a **single aggregate label** at the ribbon midpoint:
  **`"<N> txs · <ΣETH> ETH · latest <date>"`** where ΣETH is the summed weight of
  the pair's strands and `<date>` is the most-recent `block_time` among them.
- The per-strand detail remains available in the **edge table** and the existing
  **hover tooltip** on each strand.

## 5. Scope

All changes are in `TraceGraph.jsx`:
- the `curveOffset` fan-assignment loop (replace fixed spacing with the capped
  `gap`),
- `bezierPath` + `bezierMidpoint` (centered-ribbon offset; drop the coupled
  `baseCurve` for fans, keep a small bow for N=1),
- the edge-label rendering block (per-strand vs aggregate by `N` and THRESHOLD).

Keep: the arrowhead `<marker>`/geometry fix, animated flow dots, edge-direction
colors (green-in/white-out), the edge table, and hover tooltips.

## 6. Tunables

`SPREAD_MAX = 36`, `GAP_BASE = 12`, single-edge bow `= 6`, label `THRESHOLD = 4`.
All as named constants near the fan loop for easy adjustment after first look.

## 7. Edge cases

- **Bidirectional same pair** (A→B and B→A between the same two nodes) are
  distinct ordered pairs, each its own centered ribbon; if both are single
  strands they overlap on the chord but are distinguished by arrowhead direction
  and color (green incoming / white outgoing). Acceptable; not the focus.
- **Aggregate date** uses the latest `block_time`; if `block_time` is missing on
  all strands, the date segment is omitted from the aggregate label.

## 8. Verification (build + manual; no JS test runner)

- `cd dashboard/frontend && npx vite build` succeeds.
- A pair with 20+ same-direction txs renders a ribbon **≤ ~36px tall**, shallow,
  hugging the chord — not a wide bowl; strands individually visible.
- That pair shows **one** aggregate label (`N txs · ΣETH · latest …`), not a
  stack.
- A pair with ≤4 txs still shows per-strand labels.
- A single edge is near-straight; arrowheads still land on node boundaries.
- BOTH-mode bidirectional + flow dots + edge table unaffected.
