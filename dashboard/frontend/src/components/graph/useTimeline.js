/**
 * useTimeline.js
 * Timeline logic for the trace graph.
 * Pure functions — no React state, no D3 imports.
 *
 * block_time format note: edges carry block_time as a PostgreSQL-style string
 * "2026-06-28 03:02:11+00:00" (space, not T). Always normalize before parsing.
 * Edges with missing/unparseable block_time are always visible.
 */

/**
 * Safely parse a block_time string to milliseconds since epoch.
 * Returns null if the string is empty, null, or unparseable.
 */
export function parseBlockTime(block_time) {
  if (!block_time) return null;
  const normalized = String(block_time).replace(" ", "T");
  const t = new Date(normalized).getTime();
  return isNaN(t) ? null : t;
}

/**
 * Build the timeline data from an edges array.
 * Returns null if no edges have valid timestamps (timeline not applicable).
 *
 * @param {array} edges — the full edges array from graph props
 * @returns {object|null} — { minTime, maxTime, totalRange, timestampedCount }
 */
export function buildTimelineData(edges) {
  if (!edges?.length) return null;

  const times = edges
    .map(e => parseBlockTime(e.block_time))
    .filter(t => t !== null)
    .sort((a, b) => a - b);

  if (times.length < 2) return null; // need at least 2 timestamps to scrub

  return {
    minTime:          times[0],
    maxTime:          times[times.length - 1],
    totalRange:       times[times.length - 1] - times[0],
    timestampedCount: times.length,
    totalCount:       edges.length,
  };
}

/**
 * Format a timestamp in ms as "MMM DD HH:MM" — e.g. "Jun 22 00:58"
 */
export function formatTimelineTime(ms) {
  if (!ms) return "";
  return new Date(ms).toLocaleString("en-US", {
    month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false,
    timeZone: "UTC",
  });
}

/**
 * Apply timeline filter to live D3 selections.
 *
 * NEW: TimelineEntrance — future elements are fully hidden (opacity 0) and
 * non-interactive (pointer-events none), not dimmed ghosts. When the scrubber
 * moves FORWARD, elements whose timestamp just crossed animate in: nodes fade
 * + pulse up from small radius, solid edges draw themselves along their path
 * (stroke-dash sweep), flow dots start after their edge has drawn. Backward
 * scrubs and big jumps (> MAX_ANIMATED newly-visible edges, or the first
 * apply) are instant so dragging stays responsive.
 *
 * Edges with no timestamp are always shown. Node visibility follows edge
 * visibility; the seed node is always visible. Uses selection.transition()
 * (registered globally by TraceGraph's d3 import) — still no direct D3 import.
 *
 * Does NOT trigger React re-renders — mutates D3 selections directly.
 * Scrub-position memory lives on the sel object itself (sel._tlPrevTime), so
 * it naturally resets when a graph rebuild replaces selRef.current.
 *
 * @param {number}  currentTime — current timeline position in ms
 * @param {object}  sel         — selRef.current (node/link/label/dot/… selections)
 * @param {array}   edges       — full edges array (for node visibility computation)
 */
const FULL_EDGE = 0.72;
const MAX_ANIMATED = 30;
const NODE_IN_MS = 280, NODE_SETTLE_MS = 200, EDGE_DRAW_MS = 450;

function visibleNodeSet(edges, atTime, seed) {
  const vis = new Set();
  edges.forEach(e => {
    const t = parseBlockTime(e.block_time);
    if (t === null || t <= atTime) {
      if (e.from) vis.add((e.from || "").toLowerCase());
      if (e.to)   vis.add((e.to   || "").toLowerCase());
    }
  });
  if (seed) vis.add((seed || "").toLowerCase());
  return vis;
}

// Restore an element's real stroke-dasharray + arrowhead marker after a
// draw-on animation (captured in d._tlDash/_tlMarker the first time it
// animates; null dash = solid).
function restoreDraw(el, d) {
  if (d._tlDash !== undefined) {
    if (d._tlDash) el.setAttribute("stroke-dasharray", d._tlDash);
    else el.removeAttribute("stroke-dasharray");
    el.removeAttribute("stroke-dashoffset");
  }
  if (d._tlMarker) el.setAttribute("marker-end", d._tlMarker);
}

export function applyTimeline(currentTime, sel, edges) {
  if (!sel?.node || !sel?.link || !currentTime || !edges) return;

  const prev = sel._tlPrevTime;
  sel._tlPrevTime = currentTime;

  const visNow  = visibleNodeSet(edges, currentTime, sel.seed);
  const nodeVis = d => visNow.has((d.id || "").toLowerCase());
  const edgeT   = d => parseBlockTime(d.block_time);
  const edgeVis = d => { const t = edgeT(d); return t === null || t <= currentTime; };

  // An edge is "arriving" if its timestamp sits in the (prev, currentTime]
  // window of a forward scrub. Cap how many arrive animated in one tick.
  const forward = prev !== undefined && currentTime > prev;
  const newEdgeD = d => { const t = edgeT(d); return t !== null && t > prev && t <= currentTime; };
  let newCount = 0;
  if (forward) edges.forEach(e => { const t = parseBlockTime(e.block_time); if (t !== null && t > prev && t <= currentTime) newCount++; });
  const animate = forward && newCount > 0 && newCount <= MAX_ANIMATED;
  const visPrev = animate ? visibleNodeSet(edges, prev, sel.seed) : null;
  const newNodeD = d => animate && nodeVis(d) && !visPrev.has((d.id || "").toLowerCase());

  // ── Nodes ────────────────────────────────────────────────────────────
  sel.node.attr("pointer-events", d => (nodeVis(d) ? null : "none"));

  const steadyNodes = sel.node.filter(d => !newNodeD(d));
  steadyNodes.interrupt("tl")
    .attr("opacity", d => (nodeVis(d) ? 1 : 0))
    // reset radius on anything caught mid-pulse by an interrupt
    .attr("r", function (d) { return d._tlR != null ? d._tlR : this.getAttribute("r"); });

  if (animate) {
    sel.node.filter(newNodeD).interrupt("tl")
      .attr("r", function (d) {
        if (d._tlR == null) d._tlR = +this.getAttribute("r") || 6;
        return d._tlR * 0.25;
      })
      .attr("opacity", 0)
      .transition("tl").duration(NODE_IN_MS)
        .attr("opacity", 1)
        .attr("r", d => d._tlR * 1.22)           // brief overshoot = arrival pulse
      .transition().duration(NODE_SETTLE_MS)
        .attr("r", d => d._tlR);
  }

  // ── Edges ────────────────────────────────────────────────────────────
  // element opacity (not just stroke-opacity) so the fill-painted arrowhead
  // markers hide with their edge — stroke-opacity alone leaves arrows
  // floating in space on hidden edges.
  const steadyLinks = sel.link.filter(d => !(animate && newEdgeD(d)));
  steadyLinks.interrupt("tl")
    .attr("opacity", d => (edgeVis(d) ? 1 : 0))
    .attr("stroke-opacity", d => (edgeVis(d) ? FULL_EDGE : 0))
    .each(function (d) { restoreDraw(this, d); }); // clean up interrupted draw-ons

  if (animate) {
    const arriving = sel.link.filter(newEdgeD);
    arriving.each(function (d) {
      if (d._tlDash === undefined) d._tlDash = this.getAttribute("stroke-dasharray"); // null = solid
      if (!d._tlMarker) d._tlMarker = this.getAttribute("marker-end");
      if (d._tlLen == null) { try { d._tlLen = this.getTotalLength(); } catch { d._tlLen = 0; } }
    });
    // Solid edges draw themselves from sender to receiver; the arrowhead is
    // detached during the draw (it sits at the path END from frame one and
    // would spoil the arrival) and restored when the ink reaches the target.
    arriving.filter(d => !d._tlDash && d._tlLen > 0).interrupt("tl")
      .attr("opacity", 1)
      .attr("stroke-opacity", FULL_EDGE)
      .attr("marker-end", null)
      .attr("stroke-dasharray", d => `${d._tlLen} ${d._tlLen}`)
      .attr("stroke-dashoffset", d => d._tlLen)
      .transition("tl").duration(EDGE_DRAW_MS)
        .attr("stroke-dashoffset", 0)
        .on("end", function (d) { restoreDraw(this, d); });
    // Legitimately dashed edges (cluster strands etc.) just fade in.
    arriving.filter(d => !!d._tlDash || !(d._tlLen > 0)).interrupt("tl")
      .attr("opacity", 1)
      .attr("stroke-opacity", 0)
      .transition("tl").duration(EDGE_DRAW_MS)
        .attr("stroke-opacity", FULL_EDGE);
  }

  // ── Everything that rides on nodes/edges ────────────────────────────
  // Node labels + their backgrounds, risk badges, sanction text, entity
  // badges: follow node visibility and stop capturing pointer events while
  // hidden. (Previously these stayed visible/hoverable on ghost elements.)
  [sel.label, sel.labelRect, sel.badge, sel.sanctText, sel.entityBadge].forEach(s => {
    if (!s) return;
    s.interrupt("tl")
     .attr("opacity", d => (nodeVis(d) ? 1 : 0))
     .attr("pointer-events", d => (nodeVis(d) ? null : "none"));
  });

  // Invisible pair-level hit paths stop capturing hover/click on hidden pairs.
  if (sel.linkHit) sel.linkHit.attr("pointer-events", d => (edgeVis(d) ? null : "none"));
  // Pair amount labels are HOVER-ONLY (resting opacity 0, shown by linkHit's
  // mouseenter). Never force them visible — only force-hide the ones whose
  // pair is hidden, in case one was mid-hover when the scrubber moved.
  if (sel.edgeLabel) {
    sel.edgeLabel.filter(d => !edgeVis(d)).interrupt("tl").attr("opacity", 0);
  }

  // Flow dots: hidden on future edges; on freshly drawn edges they start
  // only after the edge has finished drawing.
  if (sel.dot) {
    const steadyDots = sel.dot.filter(d => !(animate && newEdgeD(d)));
    steadyDots.interrupt("tl").attr("opacity", d => (edgeVis(d) ? 1 : 0));
    if (animate) {
      sel.dot.filter(newEdgeD).interrupt("tl")
        .attr("opacity", 0)
        .transition("tl").delay(EDGE_DRAW_MS).duration(150)
          .attr("opacity", 1);
    }
  }
}

/**
 * Remove all timeline overrides — restore graph to normal state.
 */
export function clearTimeline(sel) {
  if (!sel?.node || !sel?.link) return;
  sel._tlPrevTime = undefined;
  sel.node.interrupt("tl")
    .attr("opacity", null)
    .attr("pointer-events", null)
    .attr("r", function (d) { return d._tlR != null ? d._tlR : this.getAttribute("r"); });
  sel.link.interrupt("tl")
    .attr("opacity", null)
    .attr("stroke-opacity", null)
    .each(function (d) { restoreDraw(this, d); });
  [sel.label, sel.labelRect, sel.badge, sel.sanctText, sel.entityBadge].forEach(s => {
    if (!s) return;
    s.interrupt("tl").attr("opacity", null).attr("pointer-events", null);
  });
  // Hover-only labels rest at opacity 0 (NOT removed — no attribute means
  // fully visible); hit paths just get their pointer events back.
  if (sel.edgeLabel) sel.edgeLabel.interrupt("tl").attr("opacity", 0);
  if (sel.linkHit)   sel.linkHit.attr("pointer-events", null);
  if (sel.dot) sel.dot.interrupt("tl").attr("opacity", null);
}
