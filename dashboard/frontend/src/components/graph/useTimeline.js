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
 * Edges with block_time <= currentTime are shown; others are dimmed.
 * Edges with no timestamp are always shown.
 * Node visibility follows edge visibility.
 *
 * Does NOT trigger React re-renders — mutates D3 selections directly.
 *
 * @param {number}  currentTime — current timeline position in ms
 * @param {object}  sel         — selRef.current { node, link, label, nodeTypeMap }
 * @param {array}   edges       — full edges array (for node visibility computation)
 */
export function applyTimeline(currentTime, sel, edges) {
  if (!sel?.node || !sel?.link || !currentTime || !edges) return;

  const DIM   = 0.04;
  const FULL_NODE = 1;
  const FULL_EDGE = 0.72;

  // Compute which nodes are visible at this timestamp
  const visibleNodes = new Set();
  edges.forEach(e => {
    const t = parseBlockTime(e.block_time);
    // No timestamp → always visible
    if (t === null || t <= currentTime) {
      if (e.from) visibleNodes.add((e.from || "").toLowerCase());
      if (e.to)   visibleNodes.add((e.to   || "").toLowerCase());
    }
  });

  sel.node.attr("opacity", d =>
    visibleNodes.has((d.id || "").toLowerCase()) ? FULL_NODE : DIM
  );

  sel.link.attr("stroke-opacity", d => {
    const t = parseBlockTime(d.block_time);
    // No timestamp → always visible (treat as timeless edge)
    if (t === null) return FULL_EDGE;
    return t <= currentTime ? FULL_EDGE : DIM;
  });

  if (sel.label) {
    sel.label.attr("opacity", d =>
      visibleNodes.has((d.id || "").toLowerCase()) ? 1 : DIM
    );
  }

  // Flow dots are bound to the same links data as sel.link, so block_time is
  // directly on the datum. Hide future-edge dots fully (opacity 0) — a faint
  // ghost dot riding an invisible edge reads as noise, not signal.
  if (sel.dot) {
    sel.dot.attr("opacity", d => {
      const t = parseBlockTime(d.block_time);
      if (t === null) return 1;          // no timestamp → always visible
      return t <= currentTime ? 1 : 0;   // future edges: dot fully hidden
    });
  }
}

/**
 * Remove all timeline opacity overrides — restore graph to normal state.
 */
export function clearTimeline(sel) {
  if (!sel?.node || !sel?.link) return;
  sel.node.attr("opacity",        null);
  sel.link.attr("stroke-opacity", null);
  if (sel.label) sel.label.attr("opacity", null);
  if (sel.dot)   sel.dot.attr("opacity", null);
}
