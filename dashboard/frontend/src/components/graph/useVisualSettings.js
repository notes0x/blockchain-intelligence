/**
 * useVisualSettings.js
 * Node visual-risk emphasis: border color + width by address category.
 * Extracted from the inline stroke logic in TraceGraph.jsx so the full
 * category taxonomy (not just `sanctioned`) drives node border emphasis.
 *
 * Pure functions — safe to call from D3 attr callbacks.
 */

// Border stroke color by category. `sanctioned` keeps its pre-existing
// orange emphasis; the remaining cases extend coverage to the live DB
// taxonomy (scam/hot_wallet/deposit_wallet/…).
export function riskBorderColor(type) {
  switch (type) {
    case "sanctioned":     return "#F97316";   // orange (existing base)
    case "scam":           return "#EF4444";   // red
    case "hot_wallet":     return "#22C55E";   // green (trusted exchange infra)
    case "deposit_wallet": return "#60A5FA";   // blue (CEX deposit)
    case "cold_storage":   return "#22C55E";   // green (trusted)
    case "whale":          return "#FBBF24";   // yellow (notable)
    case "contract":       return "#374151";   // dim
    case "institution":    return "#22C55E";   // green
    default:               return "#0f1524";   // default node stroke
  }
}

// Border stroke width by category. `sanctioned` retains its strong width-3
// emphasis (top-risk, score 100); other emphasised types get 2–2.5, and
// everything else falls back to the default 1.5.
export function riskBorderWidth(type) {
  switch (type) {
    case "sanctioned":   return 3;
    case "scam":         return 2.5;
    case "hot_wallet":   return 2;
    case "cold_storage": return 2;
    case "institution":  return 2;
    default:             return 1.5;
  }
}
