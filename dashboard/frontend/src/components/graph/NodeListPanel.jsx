// dashboard/frontend/src/components/graph/NodeListPanel.jsx
// NEW: VisibilityWorkspace — interactive roster of every discovered address.
// Each row: short address, category, visible-tx count, eye toggle, prune.
// Hidden and auto-orphaned rows render dimmed. Pure view — mutations happen
// through the callbacks TraceTab owns.
import { useMemo, useState } from "react";
import CopyAddress from "../CopyAddress.jsx";
import { resolveVisibility } from "./visibility.js";

const MONO = { fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", letterSpacing: "0.02em" };

export default function NodeListPanel({
  edges = [], nodes = [], seed = "",
  hiddenNodes = new Set(), hiddenEdges = new Set(),
  onToggleNode = () => {}, onPruneBranch = () => {}, onInvestigate,
  onHover = () => {},   // called with lowercase address on row enter, null on leave
}) {
  const [sortKey, setSortKey] = useState("txCount"); // txCount | category
  const seedL = (seed || "").toLowerCase();

  const typeMap = useMemo(() => {
    const m = new Map();
    nodes.forEach((n) => m.set((n.id || "").toLowerCase(), n.type || "unknown"));
    return m;
  }, [nodes]);

  const rows = useMemo(() => {
    const resolved = resolveVisibility(edges, hiddenNodes, hiddenEdges, seedL);
    const counts = new Map(); // addr -> { total, visible }
    edges.forEach((e, i) => {
      const key = e._visKey;
      [((e.from || "").toLowerCase()), ((e.to || "").toLowerCase())].forEach((a) => {
        if (!a) return;
        if (!counts.has(a)) counts.set(a, { total: 0, visible: 0 });
        counts.get(a).total += 1;
        if (resolved.visibleEdgeKeys.has(key)) counts.get(a).visible += 1;
      });
    });
    const out = [...counts.entries()].map(([addr, c]) => ({
      addr,
      isSeed: addr === seedL,
      category: typeMap.get(addr) || "unknown",
      txCount: c.total,
      visibleTx: c.visible,
      hidden: hiddenNodes.has(addr),
      orphaned: resolved.orphanedNodeIds.has(addr),
    }));
    out.sort((a, b) => {
      if (a.isSeed !== b.isSeed) return a.isSeed ? -1 : 1; // seed pinned first
      if (sortKey === "category") return a.category.localeCompare(b.category) || b.txCount - a.txCount;
      return b.txCount - a.txCount;
    });
    return out;
  }, [edges, hiddenNodes, hiddenEdges, seedL, typeMap, sortKey]);

  const hiddenCount = rows.filter((r) => r.hidden || r.orphaned).length;

  return (
    <div style={{ background: "var(--bg-card)", border: "1px solid var(--border-normal)", borderRadius: 2, overflow: "hidden" }}>
      <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--border-dim)",
                    display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <span style={{ ...MONO, fontSize: "0.60rem", letterSpacing: "0.12em", color: "var(--text-secondary)" }}>
          NODE LIST — {rows.length} ADDRESSES{hiddenCount ? ` · ${hiddenCount} HIDDEN` : ""}
        </span>
        <button
          onClick={() => setSortKey((k) => (k === "txCount" ? "category" : "txCount"))}
          style={{ ...MONO, fontSize: "0.55rem", background: "transparent", cursor: "pointer",
                   border: "1px solid var(--border-normal)", borderRadius: 2,
                   color: "var(--text-secondary)", padding: "3px 8px" }}
        >
          SORT: {sortKey === "txCount" ? "TX COUNT" : "CATEGORY"}
        </button>
      </div>
      <div style={{ overflowY: "auto", maxHeight: 420 }}>
        {rows.map((r) => (
          <div key={r.addr}
               onMouseEnter={() => onHover(r.addr)}
               onMouseLeave={() => onHover(null)}
               style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 10px",
                        borderBottom: "1px solid var(--border-dim)",
                        opacity: r.hidden || r.orphaned ? 0.35 : 1 }}>
            <button
              onClick={() => onToggleNode(r.addr)}
              disabled={r.isSeed}
              title={r.isSeed ? "The trace seed cannot be hidden"
                    : r.hidden ? "Show this address in the graph" : "Hide this address from the graph"}
              style={{ background: "none", border: "none", padding: 0, fontSize: "0.7rem",
                       cursor: r.isSeed ? "not-allowed" : "pointer",
                       color: r.hidden ? "var(--text-secondary)" : "var(--accent-cyan)" }}
            >
              {r.hidden ? "◌" : "◉"}
            </button>
            <CopyAddress address={r.addr}>
              <button onClick={() => onInvestigate?.(r.addr)} title={r.addr}
                      style={{ ...MONO, background: "none", border: "none", cursor: "pointer",
                               color: r.isSeed ? "var(--accent-amber)" : "var(--text-secondary)", padding: 0 }}>
                {r.addr.slice(0, 8)}·····{r.addr.slice(-6)}
              </button>
            </CopyAddress>
            <span style={{ ...MONO, fontSize: "0.55rem", color: "var(--text-secondary)", flex: 1 }}>
              {r.isSeed ? "SEED" : r.category}{r.orphaned && !r.hidden ? " · orphaned" : ""}
            </span>
            <span style={{ ...MONO, color: "var(--accent-cyan)" }}>{r.visibleTx}/{r.txCount} tx</span>
            {!r.isSeed && (
              <button onClick={() => onPruneBranch(r.addr)} title="Prune everything reachable only through this address"
                      style={{ ...MONO, fontSize: "0.55rem", background: "transparent", cursor: "pointer",
                               border: "1px solid var(--border-normal)", borderRadius: 2,
                               color: "var(--text-secondary)", padding: "2px 6px" }}>
                ✂
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
