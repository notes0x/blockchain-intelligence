/**
 * annotationTags.js
 * Pure client-side tag parsing for node/transaction annotations
 * (graph/AnnotationEditor.jsx). No D3/DOM/React deps, unit-testable exactly
 * like pathHighlight.js / nodeIntelNormalize.js.
 */

/**
 * Parse a free-text tag input (comma- or newline-separated) into a clean,
 * deduped array of lowercase strings. Trims whitespace, drops empties.
 * "Mixer, mixer,  High-Risk\nBRIDGE" -> ["mixer", "high-risk", "bridge"]
 */
export function parseTags(raw) {
  if (!raw) return [];
  const seen = new Set();
  const out = [];
  String(raw)
    .split(/[,\n]+/)
    .map((t) => t.trim().toLowerCase())
    .filter(Boolean)
    .forEach((t) => {
      if (!seen.has(t)) { seen.add(t); out.push(t); }
    });
  return out;
}
