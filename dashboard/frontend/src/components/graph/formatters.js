import { useState, useEffect, useRef, useCallback } from "react";
// NEW: NodeTxAnnotations — notes + tags on this transaction, persisted as a
// Phase-10 note case artifact (ref_id = tx_hash). Purely additive.
import AnnotationEditor from "./AnnotationEditor.jsx";

// ── Shared formatter helpers ──────────────────────────────────────────────
// Edge amounts are ETH/token (trace weights), not USD. formatEdgeAmount is shared
// between TraceGraph.jsx and EdgeInvestigationPanel.jsx to avoid duplication.
export function formatEdgeAmount(weight, symbol = "ETH") {
  const w = parseFloat(weight) || 0;
  if (w >= 1_000_000) return `${(w / 1_000_000).toFixed(1)}M ${symbol}`;
  if (w >= 1_000)     return `${(w / 1_000).toFixed(1)}K ${symbol}`;
  if (w >= 1)         return `${w.toFixed(2)} ${symbol}`;
  return `${w.toFixed(4)} ${symbol}`;
}

function formatUsd(v) {
  if (v == null) return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000)     return `$${(n / 1_000).toFixed(1)}K`;
  return `$${n.toFixed(2)}`;
}

function abbrev(addr) {
  if (!addr) return "—";
  return addr.length > 12 ? `${addr.slice(0, 6)}…${addr.slice(-4)}` : addr;
}