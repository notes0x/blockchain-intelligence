import { useState, useEffect, useRef, useMemo } from "react";
import NodeIntelPanel from "./NodeIntelPanel.jsx";
import { normalizeTraceIntel } from "./nodeIntelNormalize.js";

/**
 * NodeInvestigationPanel
 *
 * Lightweight node intelligence panel opened from the graph context menu.
 * Identity + risk come from GET /api/node/intelligence/<address>; graph
 * activity (inflow/outflow/degree/first-last-seen) and exposure are computed
 * client-side from the edges/nodes props, so the panel still renders for
 * addresses not in the DB.
 *
 * NEW: InvestigateIntelPanel — this is now a thin container: it owns the
 * fetch + normalizes the result (via nodeIntelNormalize.js's
 * normalizeTraceIntel, pure/shared with the Investigate-context panel) and
 * hands the result to NodeIntelPanel.jsx, which does all the rendering. The
 * external prop contract is UNCHANGED from before this refactor — nothing
 * that renders this component needs to change.
 *
 * Props:
 *   address       string  — node address to inspect
 *   chain         string  — chain containing the node
 *   edges         array   — full edges array from graph (for client-side metrics)
 *   nodes         array   — full nodes array from graph (for exposure)
 *   seedAddress   string  — current trace seed
 *   onClose       fn      — dismiss panel
 *   onInvestigate fn      — launch full investigation with address
 *   onTrace       fn(addr, dir) — trace forward/backward from this node
 */
export default function NodeInvestigationPanel({
  address, chain = "ethereum", edges = [], nodes = [], seedAddress, onClose, onInvestigate, onTrace,
}) {
  const [data, setData]       = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);
  const abortRef = useRef(null);

  // Fetch intelligence on mount and whenever the address changes.
  useEffect(() => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    fetch(`/api/node/intelligence/${address}?chain=${encodeURIComponent(chain)}`, { signal: ctrl.signal })
      .then((r) => r.json().then((j) => ({ ok: r.ok, j })))
      .then(({ ok, j }) => {
        if (!ok) throw new Error(j?.error || "request failed");
        setData(j);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name === "AbortError") return;
        setError(err.message || "failed");
        setLoading(false);
      });
    return () => ctrl.abort();
  }, [address, chain]);

  const intel = useMemo(
    () => normalizeTraceIntel({ address, apiData: data, edges, nodes }),
    [address, data, edges, nodes]
  );

  const actions = [
    { key: "investigate", label: "🔍 Investigate",   onClick: () => { onInvestigate?.(address); onClose?.(); } },
    { key: "trace-fwd",   label: "→ Trace forward",  onClick: () => { onTrace?.(address, "forward"); onClose?.(); } },
    { key: "trace-back",  label: "← Trace backward", onClick: () => { onTrace?.(address, "backward"); onClose?.(); } },
  ];

  return (
    <NodeIntelPanel
      variant="drawer"
      intel={intel}
      loading={loading}
      error={error}
      address={address}
      actions={actions}
      onClose={onClose}
    />
  );
}
