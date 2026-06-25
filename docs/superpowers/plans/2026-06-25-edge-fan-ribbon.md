# Edge Fan Ribbon Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Render multi-tx edge fans as a tight, centered ribbon hugging the chord (≤36px tall regardless of tx count) and collapse per-strand labels to one aggregate label once a pair has 5+ transactions.

**Architecture:** Decouple strand *spread* from curve *depth* by making `curveOffset` the direct perpendicular control-point offset (no `baseCurve` coupling). The fan loop caps the total spread; `bezierPath`/`bezierMidpoint` place each strand's control point at `chord-midpoint + normal·curveOffset`. Labels are driven by a computed `labelData` set (per-strand or one aggregate per pair).

**Tech Stack:** React 18 (no TS), D3 v7, Vite. Single file: `dashboard/frontend/src/components/TraceGraph.jsx`.

## Global Constraints

- No TypeScript; `.jsx` only. Rebuild after changes: `cd dashboard/frontend && npx vite build`.
- **No JS test runner exists.** Do not add one. Per-task verification = `npx vite build` succeeds + the manual visual checks listed (you cannot run the browser; describe them).
- Tunable constants (exact values): `SPREAD_MAX = 36`, `GAP_BASE = 12`, single-edge bow `= 6`, label `THRESHOLD = 4` (per-strand for N≤4, aggregate for N≥5).
- Edge colors (green-in/white-out), arrowhead markers, animated flow dots, edge table, and hover tooltips must keep working.
- Spec: `docs/superpowers/specs/2026-06-25-edge-fan-ribbon-design.md`.

---

## File Structure

- `dashboard/frontend/src/components/TraceGraph.jsx` — **modify** only. Three regions:
  - the `curveOffset` fan-assignment loop (~623-641),
  - `bezierPath` (~506-543) + `bezierMidpoint` (~547-570),
  - the `edgeLabel` rendering block (~857-894) + its `labelData` source.

---

## Task 1: Centered-ribbon geometry

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` — fan loop (~623-641), `bezierPath` (~506-543), `bezierMidpoint` (~547-570)

**Interfaces:**
- Produces: each `link` carries `link.curveOffset` (px, the perpendicular control-point offset) and `link.pairCount` (N, the strand count of its pair — consumed by Task 2). `bezierPath`/`bezierMidpoint` interpret `curveOffset` as the direct perpendicular offset.

- [ ] **Step 1: Replace the fan-assignment loop** (currently fixed `MULTI_TX_SPACING = 55`). Replace the block from `const MULTI_TX_SPACING = 55;` through the closing `});` of the second `links.forEach` with:

```jsx
    // Fan multi-tx edges between the same pair into a TIGHT centered ribbon:
    // curveOffset is the perpendicular control-point offset (px). The whole fan
    // spans at most SPREAD_MAX regardless of N (gap auto-shrinks); the middle
    // strand sits on the chord (offset 0). A lone edge gets a gentle bow.
    const SPREAD_MAX = 36;   // px — hard cap on total ribbon height
    const GAP_BASE   = 12;   // px — strand spacing when the pair has few txs
    const SINGLE_BOW = 6;    // px — gentle bow for a lone edge
    const pairCount = new Map();
    links.forEach(link => {
      const key = `${link.source}|${link.target}`;
      pairCount.set(key, (pairCount.get(key) || 0) + 1);
    });
    const pairIndex = new Map();
    links.forEach(link => {
      const key = `${link.source}|${link.target}`;
      const N   = pairCount.get(key);
      const idx = pairIndex.get(key) || 0;
      pairIndex.set(key, idx + 1);
      link.pairCount = N;
      if (N === 1) {
        link.curveOffset = SINGLE_BOW;
      } else {
        const gap = Math.min(GAP_BASE, SPREAD_MAX / (N - 1));
        link.curveOffset = (idx - (N - 1) / 2) * gap;
      }
    });
```

- [ ] **Step 2: Simplify `bezierPath`** — `curveOffset` is now the direct perpendicular offset; drop `baseCurve` and the rotated-endpoint branch (the offsets are small enough that the un-rotated endpoint + offset control point gives a clean tangent, and endpoints are still clipped to the node boundary). Replace the body of `bezierPath` (from `const rSrc` through the final `return ...;`) with:

```jsx
    const rSrc = rScale(source.totalEth) + 2;
    const rTgt = rScale(target.totalEth) + 2;
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    const len = Math.sqrt(dx * dx + dy * dy) || 1;
    const x1 = source.x + (dx / len) * rSrc;
    const y1 = source.y + (dy / len) * rSrc;
    const x2 = target.x - (dx / len) * rTgt;
    const y2 = target.y - (dy / len) * rTgt;
    const midX = (x1 + x2) / 2, midY = (y1 + y2) / 2;
    const elen = Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2) || 1;
    // curveOffset IS the perpendicular control-point offset (px) — no baseCurve,
    // so spread and depth are decoupled and the (capped) fan hugs the chord.
    const nx = -(y2 - y1) / elen * curveOffset;
    const ny =  (x2 - x1) / elen * curveOffset;
    return `M ${x1} ${y1} Q ${midX + nx} ${midY + ny} ${x2} ${y2}`;
```

- [ ] **Step 3: Match `bezierMidpoint`** — replace its `baseCurve`/`curvature` lines with the same direct-offset normal so labels/dots sit on their strand. Replace from `const baseCurve = Math.min(edgeLen * 0.18, 50);` through the `const ny = ...` line with:

```jsx
    const elen = Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2) || 1;
    const nx = -(y2 - y1) / elen * curveOffset;
    const ny =  (x2 - x1) / elen * curveOffset;
```

(Keep the existing `const cpX = midX + nx; const cpY = midY + ny;` and the `return { x: 0.25*x1 + 0.5*cpX + 0.25*x2, ... }`. Note: `bezierMidpoint` still computes `midX/midY/edgeLen` above — if you renamed `edgeLen`→`elen`, update the `return` references; simplest is to keep the variable named `edgeLen` and just swap the two offset lines.)

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: succeeds, no errors.

- [ ] **Step 5: Manual verification**

Run a trace with a high-tx pair (e.g. the 0xa980 ↔ 0x6f0a / 0xd602 set, 20+ txs). Confirm: the fan is a **tight ribbon ≤ ~36px tall** hugging the straight line — not a wide bowl; strands individually visible; the middle strand is ~straight; outer strands bow symmetrically (~18px max). A single edge is near-straight with a faint bow. Arrowheads still land on node boundaries. Flow dots still travel along their strand.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): centered tight-ribbon edge fans (decouple spread from depth)"
```

---

## Task 2: Aggregate labels for high-tx pairs

**Files:**
- Modify: `dashboard/frontend/src/components/TraceGraph.jsx` — the `edgeLabel` block (~857-894); add a `labelData` builder just before it.

**Interfaces:**
- Consumes: `link.pairCount` and `link.curveOffset` from Task 1; `links` with resolved `source`/`target` node objects (post-`forceLink`), `weight`, `block_time`.
- Produces: `edgeLabel` bound to `labelData` entries `{ kind: "strand"|"agg", source, target, curveOffset, weight, block_time, count }`. Positioning (`bezierMidpoint(d.source, d.target, rScale, d.curveOffset)`) and the category-filter `display` logic work unchanged because each entry carries `source`/`target`/`curveOffset`.

- [ ] **Step 1: Build `labelData` immediately before the `const edgeLabel = ...` line** (~857). Per-strand for N≤4; one aggregate per pair for N≥5:

```jsx
    // Phase: fan labels — per-strand for small pairs, one aggregate for big ones,
    // so a tight ribbon never stacks an unreadable column of labels.
    const LABEL_THRESHOLD = 4; // per-strand for N≤4, aggregate for N≥5
    const labelData = [];
    const aggSeen = new Set();
    links.forEach((link) => {
      const key = `${link.source.id || link.source}|${link.target.id || link.target}`;
      if (link.pairCount <= LABEL_THRESHOLD) {
        labelData.push({
          kind: "strand", source: link.source, target: link.target,
          curveOffset: link.curveOffset, weight: link.weight, block_time: link.block_time,
        });
      } else if (!aggSeen.has(key)) {
        aggSeen.add(key);
        const strands = links.filter((l) => `${l.source.id || l.source}|${l.target.id || l.target}` === key);
        const sum = strands.reduce((s, l) => s + (l.weight || 0), 0);
        const latest = strands.map((l) => l.block_time).filter(Boolean).sort().pop() || "";
        labelData.push({
          kind: "agg", source: link.source, target: link.target,
          curveOffset: 0, weight: sum, block_time: latest, count: strands.length,
        });
      }
    });
```

- [ ] **Step 2: Bind `edgeLabel` to `labelData` and branch the render by `kind`.** Change `.data(links)` to `.data(labelData)` on the `edgeLabel` selection, and replace the `.each(function(d) { ... })` body with:

```jsx
      .each(function(d) {
        const el = d3.select(this);
        const dateStr = (bt) => {
          if (!bt) return "";
          const dt = new Date(typeof bt === "number" ? bt * 1000 : bt);
          return dt.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "2-digit" });
        };
        if (d.kind === "agg") {
          // "<N> txs · <ΣETH> ETH · latest <date>"
          const date = dateStr(d.block_time);
          el.append("tspan")
            .attr("x", 0).attr("dy", 0)
            .attr("fill", "#94A3B8").attr("font-size", 10).attr("font-family", "monospace").attr("font-weight", 500)
            .text(`${d.count} txs · ${formatEdgeAmount(d.weight, "ETH")}`);
          if (date) {
            el.append("tspan")
              .attr("x", 0).attr("dy", "1.3em")
              .attr("fill", "#94A3B8").attr("font-size", 8).attr("font-family", "monospace")
              .text(`latest ${date}`);
          }
        } else {
          // per-strand: amount + date (unchanged behavior)
          el.append("tspan")
            .attr("x", 0).attr("dy", 0)
            .attr("fill", "#94A3B8").attr("font-size", 10).attr("font-family", "monospace").attr("font-weight", 500)
            .text(formatEdgeAmount(d.weight, "ETH"));
          const date = dateStr(d.block_time);
          if (date) {
            el.append("tspan")
              .attr("x", 0).attr("dy", "1.3em")
              .attr("fill", "#94A3B8").attr("font-size", 8).attr("font-family", "monospace")
              .text(date);
          }
        }
      });
```

- [ ] **Step 3: Confirm positioning + category-filter still bind.** The tick handler (`edgeLabel.attr("transform", (d) => { const mid = bezierMidpoint(d.source, d.target, rScale, d.curveOffset || 0); ... })`, ~1256) and the initial transform (~938) already key on `d.source`/`d.target`/`d.curveOffset`, which every `labelData` entry carries — no change needed. Check the category-filter line `s.edgeLabel.attr("display", linkDisplay)` (~421): if `linkDisplay` reads `d.source`/`d.target` node identity it works unchanged; if it assumed one label per link by index, confirm it still hides labels whose endpoint is in a hidden category (it should, since entries carry the node objects). If `formatEdgeAmount` isn't already in scope at this point, confirm it's the same helper used by the original block (it is — reused verbatim).

- [ ] **Step 4: Build**

Run: `cd dashboard/frontend && npx vite build`
Expected: succeeds.

- [ ] **Step 5: Manual verification**

- A pair with ≥5 txs shows **one** label: `"<N> txs · <ΣETH> ETH · latest <date>"` at the ribbon midpoint — no stacked column.
- A pair with ≤4 txs still shows per-strand amount+date labels.
- A single edge shows its one amount+date label.
- Category filter (hide a node type) still hides the corresponding edges' labels.
- Edge table + hover tooltips unaffected.

- [ ] **Step 6: Commit**

```bash
git add dashboard/frontend/src/components/TraceGraph.jsx
git commit -m "feat(trace-graph): aggregate edge labels for high-tx pairs (N>=5)"
```

---

## Self-Review

**Spec coverage:** §3 geometry → Task 1 (fan loop cap + decoupled `bezierPath`/`bezierMidpoint`, single-edge bow). §4 labels → Task 2 (per-strand ≤4, aggregate ≥5 with `N txs · ΣETH · latest date`). §5 scope → both tasks, `TraceGraph.jsx` only. §6 tunables → named constants in Task 1 Step 1 + Task 2 Step 1. §7 edge cases → bidirectional pairs are distinct keys (each its own ribbon; single strands bow to opposite visual sides via opposite normals); aggregate date omitted when no `block_time` (Step 2 `if (date)`). §8 verification → Step 5 of each task.

**Placeholder scan:** No TBD/TODO; all code steps contain the literal code.

**Type/name consistency:** `link.pairCount`, `link.curveOffset`, `labelData` entry shape `{kind, source, target, curveOffset, weight, block_time, count}`, `LABEL_THRESHOLD`, `SPREAD_MAX`, `GAP_BASE`, `SINGLE_BOW` are used consistently across tasks. `bezierMidpoint`/`bezierPath` keep their signatures `(source, target, rScale, curveOffset)`. `formatEdgeAmount` is reused, not redefined.

**Known caveat for the executor:** confirm whether `bezierMidpoint` uses `edgeLen` or `elen` after Step 3 and keep the `return` references consistent (rename-or-keep, don't leave a dangling identifier).
