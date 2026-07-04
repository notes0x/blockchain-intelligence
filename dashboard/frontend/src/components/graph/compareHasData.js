/**
 * compareHasData.js — pure helper for CompareTab.jsx: distinguishes "we
 * looked and found nothing" (never investigated, never labeled, no DB row
 * at all) from "we found real data that happens to be empty in some
 * fields." Only the former should trigger CompareTab's empty-state message
 * instead of a NodeIntelPanel full of Unknown/n/a/0%.
 */
export function nodeIntelHasData(apiData) {
  if (!apiData) return false;
  return !!(
    apiData.label ||
    apiData.is_sanctioned ||
    apiData.watchlist ||
    apiData.confidence != null ||
    (apiData.signals && apiData.signals.length > 0) ||
    (apiData.aliases && apiData.aliases.length > 0) ||
    (apiData.risk_flags && apiData.risk_flags.length > 0)
  );
}
