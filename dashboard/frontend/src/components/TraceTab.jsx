import { useState, useEffect, useMemo, useRef, useCallback } from "react";
import TraceGraph from "./TraceGraph.jsx";
import CopyAddress from "./CopyAddress.jsx";
import NodeListPanel from "./graph/NodeListPanel.jsx"; // NEW: VisibilityWorkspace
import { NetworkIcon, ChevronDownIcon, ChevronUpIcon } from "./Icons.jsx";
import { fetchServerState, pushServerState } from "./graph/stateSync.js";
import { resolveDefaultCase } from "./graph/resolveDefaultCase.js";
import { contentSignature } from "./graph/snapshotSignature.js";
import { visEdgeKey, computePruneSet } from "./graph/visibility.js"; // NEW: VisibilityWorkspace
// NEW: ActiveCase — Save to Case defaults its target to the active case.
import { useActiveCase } from "../ActiveCaseContext.jsx";
// NEW: PhasePanes — phase-aware collapsible workspace (setup/running/results)
import CollapsiblePane from "./panes/CollapsiblePane.jsx";
import usePhasePanes from "./panes/usePhasePanes.js";
import { normalizeTokenTriage } from "./tokenTriage.js";

// NEW: PhasePanes — Trace defaults: the form auto-collapses to a rail the
// moment a trace runs and stays collapsed in results so the graph gets the
// full width; edge/node lists stay open (they're analysis tools). Any manual
// toggle is persisted per phase and wins over these from then on.
const TRACE_PANE_DEFAULTS = {
  setup:   { form: true,  edgeTable: true, nodeList: true },
  running: { form: false, edgeTable: true, nodeList: true },
  results: { form: false, edgeTable: true, nodeList: true },
};

const CHAINS = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];
const DEPTHS = [1, 2, 3];

// NEW: ServerSideState — 'blockchain_last_trace' is written from many call
// sites across this file and TraceGraph.jsx; these two helpers are the only
// place that also write-through to the server, so every site that persists
// or clears the trace does so consistently.
const LAST_TRACE_STATE_KEY = "last_trace";
function persistLastTrace(obj) {
  try { localStorage.setItem('blockchain_last_trace', JSON.stringify(obj)); } catch {}
  pushServerState(LAST_TRACE_STATE_KEY, obj);
}
function clearLastTrace() {
  try { localStorage.removeItem('blockchain_last_trace'); } catch {}
  pushServerState(LAST_TRACE_STATE_KEY, null);
}

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test(addr.trim());
}

// ENHANCEMENT 1 (merge traces): dedupe-append new results onto the graph
// ENHANCEMENT (segment filter): each edge also carries `segmentSeed` —
// the address that was used as the seed for the trace run that produced it.
// This lets the UI filter the edge list to a single expansion's results.
function mergeEdges(prev, next, tag = null, segmentSeed = null) {
  const key  = (e) => `${e.from}|${e.to}|${e.weight}|${e.tx_hash || ""}`;
  const seen = new Set(prev.map(key));
  const taggedNext = next
    .filter((e) => !seen.has(key(e)))
    .map((e) => {
      let out = e;
      if (tag) out = { ...out, traceDir: tag };
      if (segmentSeed) out = { ...out, segmentSeed: segmentSeed.toLowerCase() };
      return out;
    });
  // Ensure existing edges also have a traceDir (default "forward")
  const taggedPrev = tag
    ? prev.map((e) => e.traceDir ? e : { ...e, traceDir: "forward" })
    : prev;
  return [...taggedPrev, ...taggedNext];
}

// ENHANCEMENT (segment filter): register/update a trace segment record.
// Each entry: { seed, dir, edgeCount, timestamp }. A re-run of the same
// seed+dir updates in place; otherwise a new segment is appended.
function registerSegment(prevSegments, seed, dir, edgeCount) {
  const seedLower = (seed || "").toLowerCase();
  const existing = prevSegments.find(s => s.seed === seedLower && s.dir === dir);
  if (existing) {
    return prevSegments.map(s =>
      s === existing ? { ...s, edgeCount, timestamp: Date.now() } : s
    );
  }
  return [
    ...prevSegments,
    { seed: seedLower, dir, edgeCount, timestamp: Date.now() },
  ];
}

function mergeNodeLists(prev, next) {
  const seen = new Set(prev.map((n) => n.id));
  return [...prev, ...next.filter((n) => !seen.has(n.id))];
}

function colorLine(line) {
  if (/error|exception|traceback|fail/i.test(line)) return "text-red-400";
  if (/warning|warn/i.test(line)) return "text-yellow-400";
  if (/✅|success|complete|done/i.test(line)) return "text-green-400";
  if (/🚨|critical|high.severity/i.test(line)) return "text-red-500";
  if (/🔴|high/i.test(line)) return "text-orange-400";
  if (/═{3,}|─{3,}/.test(line)) return "text-slate-400";
  if (/INTELLIGENCE REPORT|BALANCE SHEET|RISK FLAGS|IDENTITY|COUNTERPARTIES/i.test(line))
    return "text-cyan-400 font-bold";
  return "text-slate-300";
}

function GraphIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <circle cx="2" cy="6" r="1.5" />
      <circle cx="10" cy="2" r="1.5" />
      <circle cx="10" cy="10" r="1.5" />
      <line x1="3.4" y1="5.3" x2="8.6" y2="2.7" />
      <line x1="3.4" y1="6.7" x2="8.6" y2="9.3" />
    </svg>
  );
}

function TerminalIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <rect x="0.75" y="1.5" width="10.5" height="9" rx="1.25" />
      <polyline points="3,4.5 5,6 3,7.5" />
      <line x1="6.5" y1="7.5" x2="9.5" y2="7.5" />
    </svg>
  );
}

function TokenTriagePanel({ triage }) {
  if (!triage) return null;
  const normalized = normalizeTokenTriage(triage);
  const status = normalized.status;
  const positions = normalized.positions;
  const queries = normalized.balanceQueries;
  const priceStates = normalized.priceStates;
  const statusColor = status === "available"
    ? "var(--accent-green)"
    : status === "disabled" ? "var(--text-dim)" : "var(--accent-amber)";

  return (
    <section style={{
      border: "1px solid var(--border-normal)", borderRadius: 4,
      background: "var(--bg-card)", padding: 12, overflow: "hidden",
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <strong style={{ fontFamily: "var(--font-mono)", fontSize: "0.68rem", letterSpacing: "0.08em" }}>
          ERC-20 TOKEN TRIAGE · LATEST TRACE SEGMENT
        </strong>
        <span style={{ color: statusColor, fontFamily: "var(--font-mono)", fontSize: "0.65rem" }}>
          {status.toUpperCase()}
        </span>
      </div>
      {status === "disabled" ? (
        <p style={{ color: "var(--text-dim)", fontSize: "0.72rem", margin: "8px 0 0" }}>
          Token tracing was disabled for this run.
        </p>
      ) : status !== "available" ? (
        <p style={{ color: "var(--accent-amber)", fontSize: "0.72rem", margin: "8px 0 0" }}>
          Token triage is unavailable ({normalized.reason || "unknown reason"}); missing data is not an empty result.
        </p>
      ) : (
        <>
          <p style={{ color: "var(--text-secondary)", fontSize: "0.68rem", margin: "8px 0" }}>
            {normalized.transferEventCount ?? "Unknown"} transfer events · {positions.length} chain/wallet/contract positions.
            {" "}Coverage: {normalized.coverageStatus} ({normalized.fetches.length} ERC-20 history fetches).
            {" "}Net units are transfer-derived over the fetched block range, not an authoritative balance.
            {" "}USD amounts use current contract-keyed prices.
          </p>
          <div style={{ color: "var(--text-dim)", fontSize: "0.65rem", marginBottom: 8 }}>
            Balance queries: {queries.queried || 0} queried · {queries.cached || 0} cached ·
            {" "}{queries.deferred || 0} per-trace deferred · {queries.deferred_daily_budget || 0} daily-budget deferred ·
            {" "}{queries.failed || 0} failed · {queries.unsupported_chain || 0} unsupported chain · {queries.skipped || 0} not eligible.
            {" "}Prices: {priceStates.available || 0} available · {priceStates.stale || 0} stale · {priceStates.unpriced || 0} unpriced · {priceStates.failed || 0} failed.
          </div>
          {positions.length === 0 ? (
            <p style={{ color: "var(--text-dim)", fontSize: "0.72rem", margin: 0 }}>
              No contract-keyed positions were built from the fetched trace range; this does not establish that the wallet has no token holdings.
            </p>
          ) : (
            <div style={{ overflowX: "auto", maxHeight: 360 }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontFamily: "var(--font-mono)", fontSize: "0.62rem", minWidth: 1380 }}>
                <thead>
                  <tr style={{ color: "var(--text-dim)", textAlign: "left", position: "sticky", top: 0, background: "var(--bg-card)" }}>
                    {["Chain / wallet", "Token contract", "Net units (raw)", "Gross flow / USD estimate", "Price state", "Candidate / review", "Balance state / value", "Counterparties"].map((heading) => (
                      <th key={heading} style={{ padding: "6px 8px", borderBottom: "1px solid var(--border-normal)" }}>{heading}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {positions.map((position) => (
                    <tr key={`${position.chain}:${position.wallet_address}:${position.contract_address}`} style={{ borderBottom: "1px solid var(--border-normal)" }}>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.chain}<br /><span style={{ color: "var(--text-dim)" }}>{position.wallet_address}</span>
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.token_symbol || "Unknown"}<br />
                        <span style={{ color: "var(--text-dim)" }}>{position.contract_address}</span>
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.net_units ?? "Unavailable"}<br />
                        <span style={{ color: "var(--text-dim)" }}>raw: {position.net_raw ?? "Unavailable"}</span>
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.gross_flow_units ?? "Unavailable"} units<br />
                        <span style={{ color: "var(--text-dim)" }}>
                          gross estimate: {position.gross_flow_usd == null ? "Unavailable" : `$${position.gross_flow_usd}`}<br />
                          net estimate: {position.net_position_usd_estimate == null ? "Unavailable" : `$${position.net_position_usd_estimate}`}<br />
                          {position.transfer_count ?? 0} transfer events
                        </span>
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.price_status === "available" ? `$${position.price_usd}` : position.price_status || "unpriced"}<br />
                        <span style={{ color: "var(--text-dim)" }}>
                          {position.price_status === "stale" && position.last_known_price_usd != null
                            ? <>last known: ${position.last_known_price_usd}<br /></>
                            : null}
                          {position.price_source || "No price source"}<br />
                          {position.price_retrieved_at || "No retrieval time"}
                        </span>
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.candidate_status || (position.candidate ? "candidate" : "not selected")}
                        {position.candidate_reasons?.length > 0 && (
                          <div style={{ color: "var(--text-dim)", marginTop: 3 }}>{position.candidate_reasons.join(", ")}</div>
                        )}
                        {position.metadata_risk && (
                          <div style={{ color: "var(--accent-amber)", marginTop: 3 }}>Metadata review: {position.metadata_risk}</div>
                        )}
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top" }}>
                        {position.balance_query_status || "unknown"}<br />
                        <span style={{ color: "var(--text-dim)" }}>
                          {position.balance_status === "available"
                            ? `${position.balance_units} (${position.balance_raw} raw) · ${position.balance_snapshot_tag || "latest"}`
                            : position.balance_status === "failed"
                              ? position.balance_error || "query failed"
                              : "no confirmed balance"}
                          <br />{position.balance_source || "No balance source"}
                          <br />{position.balance_retrieved_at || ""}
                        </span>
                      </td>
                      <td style={{ padding: 8, verticalAlign: "top", maxWidth: 280, overflowWrap: "anywhere" }}>
                        {position.counterparties?.length
                          ? position.counterparties.map((counterparty) => (
                            <div key={counterparty} style={{
                              color: position.notable_counterparties?.includes(counterparty)
                                ? "var(--accent-amber)" : "var(--text-dim)",
                            }}>
                              {position.notable_counterparties?.includes(counterparty) ? "★ " : ""}
                              {counterparty}
                            </div>
                          ))
                          : "None observed"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

// job prop = { jobId, address, chain, direction, depth, minEth, minUsd,
//              startBlock, endBlock, seedRecordCap, traceTokens } | null — lifted from App.jsx.
// Lazy initialisers read it once on mount; subsequent prop changes are ignored by useState.
export default function TraceTab({ job, onJobStart, prefillAddress, prefillChain = null, autoTraceDirection = null, onConsumed, onInvestigate, caseSnapshot = null, onCaseSnapshotConsumed }) {
  const { activeCaseId } = useActiveCase(); // NEW: ActiveCase
  const [address, setAddress] = useState(() => job?.address ?? "");
  const [chain, setChain] = useState(() => job?.chain ?? "ethereum");
  const [direction, setDirection] = useState(() => job?.direction ?? "forward");
  // BOTH mode: tracks which phase of the bidirectional trace we're in
  // null = not in BOTH mode | "forward" = running fwd | "backward" = running back
  const [bothPhase, setBothPhase]   = useState(null);
  const bothPhaseRef                = useRef(null);
  const [depth, setDepth] = useState(() => job?.depth ?? 2);
  const [minEth, setMinEth] = useState(() => job?.minEth ?? "0.1");
  // NEW: Feature3(USD trace) — optional USD threshold alongside min ETH. Blank
  // by default so an unset value doesn't change existing ETH-only behavior.
  const [minUsd, setMinUsd] = useState(() => job?.minUsd ?? "");
  const [startBlock, setStartBlock] = useState(() => job?.startBlock ?? "");
  const [endBlock, setEndBlock] = useState(() => job?.endBlock ?? "");
  const [seedRecordCap, setSeedRecordCap] = useState(() => job?.seedRecordCap ?? "");
  const [traceTokens, setTraceTokens] = useState(() => job?.traceTokens ?? true);

  const [jobId, setJobId] = useState(() => job?.jobId ?? null);
  const [streaming, setStreaming] = useState(() => !!job?.jobId);
  const [streamDone, setStreamDone] = useState(false);
  const [streamStatus, setStreamStatus] = useState(null);
  const [error, setError] = useState(null);
  const [tokenTriage, setTokenTriage] = useState(null);

  const [edges, setEdges] = useState([]);

  // NEW: VisibilityWorkspace — analyst-hidden nodes/edges. Pure view state:
  // the edges array itself is never filtered or mutated.
  const [hiddenNodes, setHiddenNodes] = useState(() => new Set());
  const [hiddenEdges, setHiddenEdges] = useState(() => new Set());
  // NEW: VisibilityWorkspace — hover channel from NodeListPanel rows to the graph
  const [nodeListHover, setNodeListHover] = useState(null);

  // Every consumer (graph, edge list, node list) needs the SAME stable edge
  // identity; computing _visKey once here avoids index drift between the raw
  // edges array and TraceGraph's cluster-collapsed copy.
  const keyedEdges = useMemo(
    () => edges.map((e, i) => (e._visKey ? e : { ...e, _visKey: visEdgeKey(e, i) })),
    [edges]
  );

  // Evaluated at call time (event handlers), so it is safe regardless of where
  // graphSeed/address are declared in the component body.
  const seedLower = () => (graphSeed || address.trim() || "").toLowerCase();

  function toggleNodeHidden(addr) {
    const a = (addr || "").toLowerCase();
    if (!a || a === seedLower()) return; // primary seed is immune
    setHiddenNodes((prev) => {
      const next = new Set(prev);
      if (next.has(a)) next.delete(a); else next.add(a);
      return next;
    });
  }

  function toggleEdgeHidden(key) {
    if (!key) return;
    setHiddenEdges((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  }

  function hideEdgeKeys(keys) {
    if (!keys?.length) return;
    setHiddenEdges((prev) => {
      const next = new Set(prev);
      keys.forEach((k) => next.add(k));
      return next;
    });
  }

  // Un-hide a specific set of edge keys (edge list's scoped RESTORE ALL —
  // the graph pill's restoreAllHidden remains the global reset).
  function showEdgeKeys(keys) {
    if (!keys?.length) return;
    setHiddenEdges((prev) => {
      const next = new Set(prev);
      keys.forEach((k) => next.delete(k));
      return next;
    });
  }

  function pruneBranch(addr) {
    const { nodes, edges: cut } = computePruneSet(
      keyedEdges, addr, seedLower(), hiddenNodes, hiddenEdges
    );
    if (!nodes.size && !cut.size) return;
    setHiddenNodes((prev) => new Set([...prev, ...nodes]));
    setHiddenEdges((prev) => new Set([...prev, ...cut]));
  }

  function restoreAllHidden() {
    setHiddenNodes(new Set());
    setHiddenEdges(new Set());
  }

  // NEW: VisibilityWorkspace — persist hidden sets into the existing last_trace
  // autosave (localStorage + server write-through) without touching its many
  // write sites: patch the current record whenever the sets change.
  // Skip the mount run: it fires with empty sets BEFORE the session-restore
  // effect reads the record, and would wipe the saved hidden state.
  const hiddenPersistReady = useRef(false);
  useEffect(() => {
    if (!hiddenPersistReady.current) { hiddenPersistReady.current = true; return; }
    try {
      const prev = JSON.parse(localStorage.getItem("blockchain_last_trace") || "null");
      if (!prev) return;
      prev.hiddenNodes = [...hiddenNodes];
      prev.hiddenEdges = [...hiddenEdges];
      persistLastTrace(prev);
    } catch {}
    // `edges` is a dep because handleDone rewrites blockchain_last_trace
    // WITHOUT the hidden keys after every trace/merge completes — this
    // re-patch puts them back (the sets themselves didn't change then).
  }, [hiddenNodes, hiddenEdges, edges]);

  const [traceNodes, setTraceNodes] = useState([]);
  // ENHANCEMENT (segment filter): each completed trace run becomes a segment.
  // "dir" is "forward" | "backward" | "both" — describes what was run.
  const [traceSegments, setTraceSegments] = useState([]);
  const [activeSegmentFilter, setActiveSegmentFilter] = useState(null); // null = "All"
  const [edgesLoading, setEdgesLoading] = useState(false);
  const [logLines, setLogLines] = useState([]);
  const [view, setView] = useState("graph"); // "graph" | "logs"
  const [restoredFrom, setRestoredFrom] = useState(null); // { address, completedAt } or null
  // NEW: SnapshotInPlaceUpdate — {caseId, artifactId, sig} of the snapshot the
  // current graph was reopened from (or last saved as). A save whose content
  // signature matches this updates that snapshot in place (layout-only) instead
  // of appending a duplicate.
  const openedSnapshotRef = useRef(null);

  // NEW: SaveToCase — inline "Save to Case" panel. An explicit, additional
  // action that bundles the displayed trace + canvas labels into one
  // case_artifacts row; entirely separate from blockchain_last_trace autosave.
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveCases, setSaveCases] = useState([]);           // selectable (non-closed) cases
  const [saveCasesLoading, setSaveCasesLoading] = useState(false);
  const [saveTargetId, setSaveTargetId] = useState("");     // "" | "__new__" | case id
  const [newCaseTitle, setNewCaseTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const [saved, setSaved] = useState(false);                // success flash, mirrors `copied`

  // ENHANCEMENT 1 (merge traces): the graph keeps its ORIGINAL seed when a
  // context-menu trace merges new hops in; the form address can differ.
  const [graphSeed, setGraphSeed] = useState(() => job?.address ?? "");
  const mergeRef = useRef(false);
  const edgesRef = useRef([]);
  const traceNodesRef = useRef([]);
  const graphSeedRef = useRef(graphSeed);
  // ENHANCEMENT (segment filter): the seed of the CURRENT trace run (merge or
  // not). graphSeedRef stays anchored to the graph's original seed for node
  // positioning; this ref tracks the per-run expansion target so each segment
  // is registered under the address it actually traced from.
  const activeTraceSeedRef = useRef(null);
  useEffect(() => { edgesRef.current = edges; }, [edges]);
  useEffect(() => { traceNodesRef.current = traceNodes; }, [traceNodes]);
  useEffect(() => { graphSeedRef.current = graphSeed; }, [graphSeed]);

  // Holds forward trace edges while backward phase is running.
  // Prevents bothPhaseRef timing issues from corrupting the merge.
  const forwardEdgesRef  = useRef([]);
  const forwardNodesRef  = useRef([]);
  const logLinesRef      = useRef([]);
  useEffect(() => { logLinesRef.current = logLines; }, [logLines]);
  const jobIdRef = useRef(null);
  useEffect(() => { jobIdRef.current = jobId; }, [jobId]);

  // NEW: Prompt16 — canvas annotation labels lifted here so they survive
  // TraceGraph re-renders (which reset any state defined inside TraceGraph).
  const [labels, setLabels] = useState(() => {
    const seed = (job?.address ?? "").toLowerCase();
    if (!seed) return {};
    try { return JSON.parse(localStorage.getItem(`trace_labels_${seed}`) || "{}"); } catch { return {}; }
  });
  const labelsKeyRef = useRef(`trace_labels_${(job?.address ?? "").toLowerCase()}`);
  // NEW: Prompt16 — prevent double graph-fetch (handleDone + useEffect both fire on done)
  const fetchedRef = useRef(false);

  // NEW: SnapshotImages — evidence images live inside TraceGraph's hook, so we
  // mirror the live map into a ref to capture it when saving a snapshot, and
  // drive a restore map back down when a snapshot is reopened. imagesRestore is
  // { images, key } | null; a fresh trace clears it so the shared per-wallet
  // manifest loads as usual.
  const imagesRef = useRef({});
  const [imagesRestore, setImagesRestore] = useState(null);

  // NEW: Prompt16 — persist labels to localStorage whenever they change
  useEffect(() => {
    const key = `trace_labels_${(graphSeed || address.trim()).toLowerCase()}`;
    labelsKeyRef.current = key;
    if (key === "trace_labels_") return; // no seed yet
    try { localStorage.setItem(key, JSON.stringify(labels)); } catch {}
  }, [labels, graphSeed, address]);

  // NEW: Restore trace from localStorage on mount. Extracted so the
  // NEW: ServerSideState fallback below (no local cache — cleared browser
  // or a different machine) can restore from the exact same code path.
  function applyRestoredTrace(state) {
    setAddress(state.address);
    setDirection(state.direction);
    setDepth(state.depth);
    setMinEth(state.minEth);
    setMinUsd(state.minUsd ?? ""); // NEW: Feature3(USD trace)
    setStartBlock(state.startBlock ?? "");
    setEndBlock(state.endBlock ?? "");
    setSeedRecordCap(state.seedRecordCap ?? "");
    setTraceTokens(state.traceTokens ?? true);
    setChain(state.chain);
    setEdges(state.edges || []);
    setHiddenNodes(new Set(state.hiddenNodes || []));   // NEW: VisibilityWorkspace
    setHiddenEdges(new Set(state.hiddenEdges || []));
    setTraceNodes(state.nodes || []);
    // ENHANCEMENT (segment filter): rebuild segment buttons from the tagged
    // edges. Old sessions without segmentSeed yield an empty map, which
    // correctly hides the filter row (no crash, no special-casing).
    if (state.edges?.length) {
      const segMap = new Map();
      state.edges.forEach(e => {
        if (!e.segmentSeed) return;
        const k = e.segmentSeed;
        const dir = e.traceDir || "forward";
        const existing = segMap.get(k);
        if (existing) {
          existing.edgeCount++;
          if (existing.dir !== dir) existing.dir = "both";
        } else {
          segMap.set(k, { seed: k, dir, edgeCount: 1, timestamp: 0 });
        }
      });
      setTraceSegments([...segMap.values()]);
    }
    setLogLines(state.lines || []);
    setStreamDone(true);
    setStreaming(false);   // prevent TraceTerminal reconnecting to old job
    setJobId(null);        // prevent fetchWithRetry effect from re-firing
    setEdgesLoading(false); // ensure graph renders immediately on restore
    setView("graph");
    setGraphSeed(state.address || "");
    setRestoredFrom({ address: state.address, completedAt: state.completedAt });
    // NEW: Prompt16 — restore canvas labels from address-keyed localStorage slot
    const seed = (state.address || "").toLowerCase();
    if (seed) {
      try {
        const stored = localStorage.getItem(`trace_labels_${seed}`);
        if (stored) setLabels(JSON.parse(stored));
      } catch {}
    }
  }

  useEffect(() => {
    const saved = localStorage.getItem('blockchain_last_trace');
    if (saved) {
      try {
        applyRestoredTrace(JSON.parse(saved));
      } catch (e) {
        console.error("[TraceTab] Failed to restore trace from localStorage:", e);
        localStorage.removeItem('blockchain_last_trace');
      }
      return;
    }
    // NEW: ServerSideState — no local trace cached (fresh browser, cleared
    // storage, or a different machine). Fall back to the server's last-known
    // trace so the investigation survives exactly the scenario localStorage
    // can't handle. Primes localStorage first so TraceGraph's own read of
    // 'blockchain_last_trace' (for node x/y positions) also picks it up.
    let cancelled = false;
    fetchServerState(LAST_TRACE_STATE_KEY).then((serverState) => {
      if (cancelled || !serverState) return;
      try {
        localStorage.setItem('blockchain_last_trace', JSON.stringify(serverState));
        applyRestoredTrace(serverState);
      } catch (e) {
        console.error("[TraceTab] Failed to restore trace from server:", e);
      }
    });
    return () => { cancelled = true; };
  }, []);

  // NEW: CasesTab — restore a trace from a case artifact payload.
  // Mirrors the localStorage restore above but sources from caseSnapshot prop.
  // Only fires when caseSnapshot is non-null; never writes to localStorage.
  useEffect(() => {
    if (!caseSnapshot) return;
    try {
      setAddress(caseSnapshot.address);
      setDirection(caseSnapshot.direction);
      setDepth(caseSnapshot.depth);
      setMinEth(caseSnapshot.minEth);
      setMinUsd(caseSnapshot.minUsd ?? ""); // NEW: Feature3(USD trace)
      setStartBlock(caseSnapshot.startBlock ?? "");
      setEndBlock(caseSnapshot.endBlock ?? "");
      setSeedRecordCap(caseSnapshot.seedRecordCap ?? "");
      setTraceTokens(caseSnapshot.traceTokens ?? true);
      setChain(caseSnapshot.chain);
      setEdges(caseSnapshot.edges || []);
      setHiddenNodes(new Set(caseSnapshot.hiddenNodes || [])); // NEW: VisibilityWorkspace
      setHiddenEdges(new Set(caseSnapshot.hiddenEdges || []));
      setTraceNodes(caseSnapshot.nodes || []);
      if (caseSnapshot.edges?.length) {
        const segMap = new Map();
        caseSnapshot.edges.forEach(e => {
          if (!e.segmentSeed) return;
          const k   = e.segmentSeed;
          const dir = e.traceDir || "forward";
          const existing = segMap.get(k);
          if (existing) {
            existing.edgeCount++;
            if (existing.dir !== dir) existing.dir = "both";
          } else {
            segMap.set(k, { seed: k, dir, edgeCount: 1, timestamp: 0 });
          }
        });
        setTraceSegments([...segMap.values()]);
      }
      setLogLines(caseSnapshot.lines || []);
      setStreamDone(true);
      setStreaming(false);
      setJobId(null);
      setEdgesLoading(false);
      setView("graph");
      setGraphSeed(caseSnapshot.address || "");
      setLabels(caseSnapshot.labels || {});
      // NEW: SnapshotImages — restore exactly this snapshot's images (a unique
      // key forces the hook to reopen even if the same snapshot is reopened
      // twice). Older snapshots predate images → {} → a clean canvas.
      setImagesRestore({ images: caseSnapshot.images || {}, key: Date.now() });
      setRestoredFrom({
        address:     caseSnapshot.address,
        completedAt: caseSnapshot.completedAt,
        fromCase:    true,
      });
      // NEW: CaseReloadPersist — the opened case is now the graph on screen, so
      // persist it as the durable last-trace (localStorage + server), mirroring
      // a completed trace. Without this, a page reload runs the mount-restore
      // effect, which loads the PREVIOUS last_trace instead of the case you just
      // opened (bug: open case A -> reload -> shows the older trace/case).
      // localStorage is written synchronously here, so an immediate reload is
      // covered even before the debounced server write flushes.
      try {
        const _seed = (caseSnapshot.address || "").toLowerCase();
        if (_seed && caseSnapshot.labels) {
          // applyRestoredTrace() reads labels from this address-keyed slot on reload.
          localStorage.setItem(`trace_labels_${_seed}`, JSON.stringify(caseSnapshot.labels));
        }
        persistLastTrace({
          address:     caseSnapshot.address,
          direction:   caseSnapshot.direction,
          depth:       caseSnapshot.depth,
          minEth:      caseSnapshot.minEth,
          minUsd:      caseSnapshot.minUsd ?? "",
          startBlock:  caseSnapshot.startBlock ?? "",
          endBlock:    caseSnapshot.endBlock ?? "",
          seedRecordCap: caseSnapshot.seedRecordCap ?? "",
          traceTokens: caseSnapshot.traceTokens ?? true,
          chain:       caseSnapshot.chain,
          edges:       caseSnapshot.edges || [],
          nodes:       caseSnapshot.nodes || [],
          lines:       caseSnapshot.lines || [],
          completedAt: caseSnapshot.completedAt || new Date().toISOString(),
        });
      } catch (persistErr) {
        console.error("[TraceTab] Failed to persist reopened case as last trace:", persistErr);
      }
      // NEW: SnapshotInPlaceUpdate — remember which snapshot this is, so a later
      // save that only moved nodes updates it in place rather than duplicating.
      openedSnapshotRef.current = {
        caseId:     caseSnapshot.__caseId ?? null,
        artifactId: caseSnapshot.__artifactId ?? null,
        sig:        contentSignature(caseSnapshot),
      };
      onCaseSnapshotConsumed?.();
    } catch (e) {
      console.error("[TraceTab] Failed to restore trace from case snapshot:", e);
      onCaseSnapshotConsumed?.();
    }
  }, [caseSnapshot]);

  useEffect(() => {
    if (prefillAddress) {
      setAddress(prefillAddress);
      if (prefillChain) setChain(prefillChain);
      // NEW: InvestigateIntelPanel — actually launch the trace (not just
      // fill the address field) when the caller requested it, e.g. "Trace
      // forward/backward/both" from the embedded intel panel in the
      // Investigate view. Fresh (non-merge) launch, same as clicking
      // "Run Trace" — mirrors handleTraceFrom's fresh-launch shape.
      if (autoTraceDirection) {
        setDirection(autoTraceDirection);
        runTrace(prefillAddress, autoTraceDirection, false, prefillChain || chain);
      }
      onConsumed?.();
    }
  }, [prefillAddress, prefillChain, autoTraceDirection]);

  async function runTrace(addr, dir, merge = false, chainOverride = chain) {
    if (!addr) { setError("Enter an address."); return; }
    if (!isValidAddress(addr)) { setError("Invalid Ethereum address."); return; }
    const selectedChain = chainOverride || chain;

    mergeRef.current = merge;
    // ENHANCEMENT (segment filter): record the seed of THIS run before any merge
    // gating, so the handleDone branches tag the segment with the right address.
    activeTraceSeedRef.current = addr;
    if (!merge) {
      // NEW: Clear trace state (local + server) when starting a new trace
      clearLastTrace();
      setRestoredFrom(null);
      setEdges([]);
      setTokenTriage(null);
      setHiddenNodes(new Set());   // NEW: VisibilityWorkspace — new seed, fresh view
      setHiddenEdges(new Set());
      setTraceNodes([]);
      // ENHANCEMENT (segment filter): a brand-new trace clears segment history.
      setTraceSegments([]);
      setActiveSegmentFilter(null);
      setGraphSeed(addr);
      setLabels({}); // NEW: Prompt16 — reset canvas labels for new trace
      setImagesRestore(null); // NEW: SnapshotImages — drop snapshot override so the shared manifest loads
      forwardEdgesRef.current = [];
      forwardNodesRef.current = [];
    }

    setError(null);
    setJobId(null);
    setStreaming(false);
    setStreamDone(false);
    setLogLines([]);
    setView("graph");
    fetchedRef.current = false; // NEW: Prompt16 — reset double-fetch guard
    // Only clear phase for a brand-new single-direction trace, NOT the
    // backward leg of an in-flight BOTH run (which must stay "backward"
    // so handleDone routes through the tagged-merge branch).
    if (dir !== "both" && bothPhaseRef.current !== "backward") {
      setBothPhase(null);
      bothPhaseRef.current = null;
    }
    onJobStart?.(null);

    try {
      // BOTH mode: start with forward first, backward auto-triggers on completion
      const effectiveDir = dir === "both" ? "forward" : dir;
      if (dir === "both") {
        setBothPhase("forward");
        bothPhaseRef.current = "forward";
      } else if (bothPhaseRef.current !== "backward") {
        // Only clear phase for a brand-new single-direction trace, NOT the
        // backward leg of an in-flight BOTH run (which must stay "backward"
        // so handleDone routes through the tagged-merge branch).
        setBothPhase(null);
        bothPhaseRef.current = null;
      }
      // NEW: Feature3(USD trace) — min_usd only sent when set; blank leaves
      // the trace ETH-only (unchanged behavior).
      const minUsdNum = minUsd !== "" ? parseFloat(minUsd) : NaN;
      const parsedStartBlock = startBlock === "" ? undefined : Number(startBlock);
      const parsedEndBlock = endBlock === "" ? undefined : Number(endBlock);
      const parsedSeedCap = seedRecordCap === "" ? undefined : Number(seedRecordCap);
      if ([parsedStartBlock, parsedEndBlock, parsedSeedCap].some(
        (value) => value !== undefined && (!Number.isSafeInteger(value) || value < 0)
      )) {
        setError("Block bounds and seed record cap must be non-negative whole numbers.");
        return;
      }
      if (parsedStartBlock !== undefined && parsedEndBlock !== undefined &&
          parsedEndBlock < parsedStartBlock) {
        setError("End block must be greater than or equal to start block.");
        return;
      }

      const res = await fetch("/api/trace", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          address: addr, direction: effectiveDir, depth,
          min_eth: parseFloat(minEth) || 0.1, chain: selectedChain,
          min_usd: Number.isFinite(minUsdNum) ? minUsdNum : undefined,
          start_block: parsedStartBlock,
          end_block: parsedEndBlock,
          seed_record_cap: parsedSeedCap,
          trace_tokens: traceTokens,
        }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.error || "Server error"); return; }
      onJobStart?.({
        jobId: data.job_id, address: addr, chain: selectedChain, direction: dir, depth,
        minEth, minUsd, startBlock, endBlock, seedRecordCap, traceTokens,
      });
      setJobId(data.job_id);
      setStreaming(true);
    } catch (e) {
      setError(e.message);
    }
  }

  function handleRun() {
    runTrace(address.trim(), direction, false);
  }

  // ENHANCEMENT 1: launched from the graph's right-click menu — pre-fill
  // the form, auto-submit, and MERGE results into the existing graph
  function handleTraceFrom(addr, dir) {
    setAddress(addr);
    setDirection(dir);
    runTrace(addr, dir, true);
  }

  async function handleCancel() {
    if (!jobId) return;
    try {
      await fetch(`/api/trace/cancel/${jobId}`, { method: "POST" });
    } catch {}
    // TraceTerminal SSE will fire done+cancelled — UI updates via handleDone
  }

  // NEW: SaveToCase — open the panel and load selectable cases. Closed cases
  // are excluded as save targets (only open / awaiting_action are valid).
  // NEW: ActiveCase — defaults the target to the active case, still fully
  // overridable via the selector below.
  async function openSavePanel() {
    setSaveOpen(true);
    setSaveError(null);
    setSaved(false);
    setSaveTargetId("");
    setNewCaseTitle("");
    setSaveCasesLoading(true);
    try {
      const r = await fetch("/api/cases");
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || "Failed to load cases");
      const selectable = (d.cases || []).filter((c) => c.status !== "closed");
      setSaveCases(selectable);
      const activeIsSelectable = selectable.some((c) => String(c.id) === String(activeCaseId));
      setSaveTargetId(resolveDefaultCase(activeIsSelectable ? activeCaseId : null, null));
    } catch (e) {
      setSaveError(e.message);
      setSaveCases([]);
    } finally {
      setSaveCasesLoading(false);
    }
  }

  // NEW: SaveToCase — bundle the displayed trace (+ canvas labels) into one
  // trace_snapshot artifact on the chosen (or newly created) case. Payload is
  // the blockchain_last_trace shape PLUS `labels`.
  async function handleSaveToCase() {
    setSaveError(null);
    const seed = graphSeed || address.trim();

    // completedAt: reuse the value already written to blockchain_last_trace for
    // the displayed trace; fall back to now if that slot is absent.
    let completedAt;
    try {
      completedAt = JSON.parse(localStorage.getItem("blockchain_last_trace") || "null")?.completedAt;
    } catch {}
    if (!completedAt) completedAt = new Date().toISOString();

    // Merge the CURRENT node positions: TraceGraph writes drag positions into
    // blockchain_last_trace (not into traceNodes), so pull them from there — the
    // same source persistLastTrace uses — so a layout change is actually captured.
    const posMap = new Map();
    try {
      JSON.parse(localStorage.getItem("blockchain_last_trace") || "null")?.nodes?.forEach(n => {
        if (n && n.x !== undefined) posMap.set(n.id, [n.x, n.y]);
      });
    } catch {}

    const payload = {
      address: seed,
      direction,
      depth,
      minEth: parseFloat(minEth) || 0.1,
      minUsd: minUsd === "" ? "" : (parseFloat(minUsd) || ""), // NEW: Feature3(USD trace)
      startBlock,
      endBlock,
      seedRecordCap,
      traceTokens,
      chain,
      edges,
      nodes: traceNodes.map(n => { const p = posMap.get(n.id); return p ? { ...n, x: p[0], y: p[1] } : n; }),
      lines: logLines,
      completedAt,
      labels,
      images: imagesRef.current || {},   // NEW: SnapshotImages — freeze the on-canvas evidence images into this snapshot
      hiddenNodes: [...hiddenNodes],   // NEW: VisibilityWorkspace — curated view is part of the snapshot
      hiddenEdges: [...hiddenEdges],
    };
    // NEW: SnapshotInPlaceUpdate — signature ignores node layout, so a pure drag
    // yields the same value as the reopened snapshot (-> update in place).
    const currentSig = contentSignature(payload);

    setSaving(true);
    try {
      // Resolve the target case id — create first when "+ New case" is chosen.
      let caseId = saveTargetId;
      if (saveTargetId === "__new__") {
        const title = newCaseTitle.trim();
        if (!title) { setSaveError("Enter a title for the new case."); setSaving(false); return; }
        const cr = await fetch("/api/cases", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title, seed_address: seed, seed_chain: chain }),
        });
        const cd = await cr.json();
        if (!cr.ok) throw new Error(cd.error || "Failed to create case");
        caseId = cd.id;
      } else if (!caseId) {
        setSaveError("Select a case, or choose “+ New case”."); setSaving(false); return;
      }

      // NEW: SnapshotInPlaceUpdate — if the content is unchanged from the
      // snapshot we reopened (only node positions moved) AND we're saving to the
      // same case, UPDATE that snapshot in place. Otherwise (substantive change,
      // or a different/new case) append a new snapshot as before.
      const opened = openedSnapshotRef.current;
      const layoutOnly = !!opened && opened.artifactId != null
        && String(opened.caseId) === String(caseId)
        && opened.sig === currentSig;

      if (layoutOnly) {
        const ur = await fetch(`/api/cases/${caseId}/artifacts/${opened.artifactId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ payload }),
        });
        const ud = await ur.json();
        if (!ur.ok) throw new Error(ud.error || "Failed to update snapshot");
        // sig is unchanged; keep openedSnapshotRef pointing at this snapshot.
      } else {
        const ar = await fetch(`/api/cases/${caseId}/artifacts`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ artifact_type: "trace_snapshot", payload }),
        });
        const ad = await ar.json();
        if (!ar.ok) throw new Error(ad.error || "Failed to save snapshot");
        // This snapshot is now the working one — future layout-only saves to
        // this case update it instead of creating another duplicate.
        openedSnapshotRef.current = { caseId, artifactId: ad.id, sig: currentSig };
      }

      // Success: collapse the panel and flash confirmation (mirrors `copied`).
      setSaving(false);
      setSaveOpen(false);
      setSaveTargetId("");
      setNewCaseTitle("");
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (e) {
      setSaveError(e.message);
      setSaving(false);
    }
  }

  function handleDone({ status }) {
    setStreamDone(true);
    setStreamStatus(status);
    setStreaming(false);

    const currentJobId = jobIdRef.current;
    if (!currentJobId) return;

    fetchedRef.current = true; // claim the fetch synchronously so the fallback effect can't race in
    setEdgesLoading(true);

    const fetchWithRetry = async (maxRetries = 5) => {
      for (let attempt = 0; attempt < maxRetries; attempt++) {
        try {
          const r = await fetch(`/api/trace/result/${currentJobId}`);
          if (!r.ok) {
            if (attempt < maxRetries - 1) {
              await new Promise(res => setTimeout(res, 100 * Math.pow(2, attempt)));
            }
            continue;
          }
          const d = await r.json();
          setTokenTriage(d.token_triage || null);

          if (d.edges && d.edges.length > 0) {
            fetchedRef.current = true;

            // Read phase BEFORE any mutation so async timing can't corrupt the tag
            const isForwardPhase  = bothPhaseRef.current === "forward";
            const isBackwardPhase = bothPhaseRef.current === "backward";
            const isMergeTrace    = mergeRef.current && !isForwardPhase && !isBackwardPhase;

            let newEdges, newNodes;

            if (isForwardPhase) {
              // Phase 1 of BOTH: tag forward edges. For a MERGE-both (expanding a
              // node via the inline "+") fold them into the existing graph; for a
              // fresh RUN BOTH (merge=false) they replace. Either way the combined
              // set becomes the forward baseline the backward phase merges onto.
              const segmentSeedAddr = activeTraceSeedRef.current;
              const fwd = d.edges.map(e => ({ ...e, traceDir: "forward" }));
              newEdges = mergeRef.current
                ? mergeEdges(edgesRef.current, fwd, "forward", segmentSeedAddr)
                : fwd.map(e => ({ ...e, segmentSeed: segmentSeedAddr.toLowerCase() }));
              newNodes = mergeRef.current ? mergeNodeLists(traceNodesRef.current, d.nodes || []) : (d.nodes || []);
              // ENHANCEMENT (segment filter): register the segment as "forward" — it
              // is upgraded to "both" once the backward phase completes (see below).
              setTraceSegments(prev => registerSegment(prev, segmentSeedAddr, "forward", fwd.length));
              forwardEdgesRef.current = newEdges;
              forwardNodesRef.current = newNodes;
              setEdges(newEdges);
              setTraceNodes(newNodes);
              setEdgesLoading(false);

              const posMap = new Map();
              try {
                const prev = JSON.parse(localStorage.getItem('blockchain_last_trace') || 'null');
                (prev?.nodes || []).forEach(n => {
                  if (n.x !== undefined) posMap.set(n.id, [n.x, n.y]);
                });
              } catch {}
              persistLastTrace({
                address: graphSeedRef.current || address.trim(),
                direction, depth,
                minEth: parseFloat(minEth) || 0.1,
                minUsd: minUsd === "" ? "" : (parseFloat(minUsd) || ""), // NEW: Feature3(USD trace)
                startBlock, endBlock, seedRecordCap, traceTokens,
                chain,
                edges: newEdges,
                nodes: newNodes.map(n => { const p = posMap.get(n.id); return { ...n, x: p?.[0], y: p?.[1] }; }),
                lines: logLinesRef.current,
                completedAt: new Date().toISOString(),
              });

              // Trigger backward phase — mutate ref AFTER edges are captured
              bothPhaseRef.current = "backward";
              setBothPhase("backward");
              setTimeout(() => { runTrace(address.trim(), "backward", true); }, 600);

            } else if (isBackwardPhase) {
              // Phase 2 of BOTH: merge backward into stored forward edges
              const segmentSeedAddr = activeTraceSeedRef.current;
              const backwardEdges = d.edges.map(e => ({ ...e, traceDir: "backward" }));
              newEdges = mergeEdges(forwardEdgesRef.current, backwardEdges, "backward", segmentSeedAddr);
              newNodes = mergeNodeLists(forwardNodesRef.current, d.nodes || []);
              // ENHANCEMENT (segment filter): upgrade the segment to "both" now that
              // backward is done, and set its total to the combined edge count.
              const segTotalEdges = newEdges.filter(
                e => (e.segmentSeed || "") === segmentSeedAddr.toLowerCase()
              ).length;
              setTraceSegments(prev =>
                prev.map(s =>
                  s.seed === segmentSeedAddr.toLowerCase()
                    ? { ...s, dir: "both", edgeCount: segTotalEdges, timestamp: Date.now() }
                    : s
                )
              );
              bothPhaseRef.current = null;
              setBothPhase(null);
              setEdges(newEdges);
              setTraceNodes(newNodes);
              setEdgesLoading(false);

              const posMap = new Map();
              try {
                const prev = JSON.parse(localStorage.getItem('blockchain_last_trace') || 'null');
                (prev?.nodes || []).forEach(n => {
                  if (n.x !== undefined) posMap.set(n.id, [n.x, n.y]);
                });
              } catch {}
              persistLastTrace({
                address: graphSeedRef.current || address.trim(),
                direction, depth,
                minEth: parseFloat(minEth) || 0.1,
                minUsd: minUsd === "" ? "" : (parseFloat(minUsd) || ""), // NEW: Feature3(USD trace)
                startBlock, endBlock, seedRecordCap, traceTokens,
                chain,
                edges: newEdges,
                nodes: newNodes.map(n => { const p = posMap.get(n.id); return { ...n, x: p?.[0], y: p?.[1] }; }),
                lines: logLinesRef.current,
                completedAt: new Date().toISOString(),
              });

            } else {
              // Normal single-direction or context-menu merge trace
              const merge = mergeRef.current;
              const segmentSeedAddr = activeTraceSeedRef.current;
              const taggedD = d.edges.map(e => ({ ...e, segmentSeed: segmentSeedAddr.toLowerCase() }));
              newEdges = merge
                ? mergeEdges(edgesRef.current, taggedD, null, segmentSeedAddr)
                : taggedD;
              newNodes = merge
                ? mergeNodeLists(traceNodesRef.current, d.nodes || [])
                : (d.nodes || []);
              // ENHANCEMENT (segment filter): register this single-direction segment.
              setTraceSegments(prev => registerSegment(prev, segmentSeedAddr, direction, taggedD.length));
              setEdges(newEdges);
              setTraceNodes(newNodes);
              setEdgesLoading(false);

              const posMap = new Map();
              try {
                const prev = JSON.parse(localStorage.getItem('blockchain_last_trace') || 'null');
                (prev?.nodes || []).forEach(n => {
                  if (n.x !== undefined) posMap.set(n.id, [n.x, n.y]);
                });
              } catch {}
              persistLastTrace({
                address: graphSeedRef.current || address.trim(),
                direction, depth,
                minEth: parseFloat(minEth) || 0.1,
                minUsd: minUsd === "" ? "" : (parseFloat(minUsd) || ""), // NEW: Feature3(USD trace)
                startBlock, endBlock, seedRecordCap, traceTokens,
                chain,
                edges: newEdges,
                nodes: newNodes.map(n => { const p = posMap.get(n.id); return { ...n, x: p?.[0], y: p?.[1] }; }),
                lines: logLinesRef.current,
                completedAt: new Date().toISOString(),
              });
            }
            return;

          } else {
            if (attempt < maxRetries - 1) {
              await new Promise(res => setTimeout(res, 100 * Math.pow(2, attempt)));
            }
          }
        } catch (err) {
          if (attempt < maxRetries - 1) {
            await new Promise(res => setTimeout(res, 100 * Math.pow(2, attempt)));
          }
        }
      }
      // Retries exhausted with no edges. In BOTH mode the forward leg can be
      // legitimately empty (a seed with only inflows) — don't strand the trace:
      // record an empty forward baseline and still run the backward leg.
      if (bothPhaseRef.current === "forward") {
        forwardEdgesRef.current = [];
        forwardNodesRef.current = [];
        bothPhaseRef.current = "backward";
        setBothPhase("backward");
        setTimeout(() => { runTrace(address.trim(), "backward", true); }, 600);
        return;
      }
      // Backward-empty (or single-direction empty): clear the phase so the next
      // trace starts clean, then stop the loader.
      bothPhaseRef.current = null;
      setBothPhase(null);
      setEdgesLoading(false);
    };

    fetchWithRetry();
  }

  const handleDoneRef = useRef(handleDone);
  useEffect(() => { handleDoneRef.current = handleDone; });
  // No deps — updates after every render so the ref is always current

  const stableHandleDone = useCallback(
    (result) => handleDoneRef.current(result),
    []  // empty deps — this reference never changes
  );

  useEffect(() => {
    // Fallback fetch only when handleDone hasn't claimed it (fetchedRef) AND we're
    // not mid-BOTH (bothPhaseRef null) — otherwise it races/clobbers the merge.
    if (streamDone && jobId && edges.length === 0 && !fetchedRef.current && bothPhaseRef.current === null) {
      setEdgesLoading(true);
      // FIX 2: Retry with exponential backoff if edges still empty after initial fetch
      const fetchWithRetry = async (maxRetries = 5) => {
        for (let attempt = 0; attempt < maxRetries; attempt++) {
          try {
            const r = await fetch(`/api/trace/result/${jobId}`);
            if (!r.ok) {
              console.error(`[Trace useEffect] Graph data fetch failed: ${r.status} ${r.statusText} on attempt ${attempt + 1}`);
              if (attempt < maxRetries - 1) {
                await new Promise(resolve => setTimeout(resolve, 100 * Math.pow(2, attempt)));
              }
              continue;
            }
            const d = await r.json();
            setTokenTriage(d.token_triage || null);
            console.log(`[Trace useEffect] Graph data received on attempt ${attempt + 1}:`, d.edges?.length, 'edges,', d.nodes?.length, 'nodes');

            if (d.edges && d.edges.length > 0) {
              setEdges(d.edges);
              setTraceNodes(d.nodes || []);
              setEdgesLoading(false);
              return;
            } else {
              console.warn(`[Trace useEffect] No edges returned on attempt ${attempt + 1}`);
              if (attempt < maxRetries - 1) {
                await new Promise(resolve => setTimeout(resolve, 100 * Math.pow(2, attempt)));
              }
            }
          } catch (err) {
            console.error(`[Trace useEffect] Graph data fetch error on attempt ${attempt + 1}:`, err);
            if (attempt < maxRetries - 1) {
              await new Promise(resolve => setTimeout(resolve, 100 * Math.pow(2, attempt)));
            }
          }
        }
        console.warn('[Trace useEffect] All retries exhausted, setting empty graph state');
        setEdgesLoading(false);
      };
      fetchWithRetry();
    }
  }, [streamDone, jobId]);

  const canRun = !streaming;
  const showToggle = streamDone && (edges.length > 0 || logLines.length > 0);

  // NEW: PhasePanes — derive the work phase from state this tab already
  // holds; a phase transition applies TRACE_PANE_DEFAULTS (merged with the
  // analyst's persisted manual overrides).
  const phase = streaming ? "running" : (streamDone || edges.length > 0) ? "results" : "setup";
  const { panes, toggle: togglePane } = usePhasePanes("trace", phase, TRACE_PANE_DEFAULTS);
  const formSummary = address.trim()
    ? `${address.trim().slice(0, 6)}…${address.trim().slice(-4)} · ${direction} · d${depth}`
    : null;

  return (
    <div className="h-full flex overflow-hidden">
      {/* Controls sidebar — NEW: PhasePanes: collapses to a narrow rail while
          a trace runs / once results land, reclaiming its 256px for the graph */}
      <CollapsiblePane
        orientation="vertical"
        title="FUND TRACER"
        summary={formSummary}
        open={panes.form}
        onToggle={() => togglePane("form")}
      >
      <div style={{
        width:         "256px",
        flexShrink:    0,
        background:    "var(--bg-card)",
        borderRight:   "1px solid var(--border-normal)",
        padding:       "16px",
        display:       "flex",
        flexDirection: "column",
        gap:           "14px",
        overflowY:     "auto",
      }}>
        <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.12em", color: "var(--text-secondary)" }}>
          FUND TRACER
        </div>

        <div>
          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>TARGET ADDRESS</label>
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && canRun && handleRun()}
            placeholder="0x…"
            style={{
              width:        "100%",
              background:   "var(--bg-input)",
              border:       "1px solid var(--border-normal)",
              color:        "var(--text-primary)",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              borderRadius: "2px",
              padding:      "7px 10px",
              outline:      "none",
              boxSizing:    "border-box",
            }}
            onFocus={(e) => { e.target.style.borderColor = "var(--border-bright)"; }}
            onBlur={(e)  => { e.target.style.borderColor = "var(--border-normal)"; }}
          />
        </div>

        <div>
          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>DIRECTION</label>
          <div style={{ display: "flex", border: "1px solid var(--border-normal)", borderRadius: "2px", overflow: "hidden" }}>
            {[
              { value: "forward",  label: "→ FWD"  },
              { value: "backward", label: "← BACK" },
              { value: "both",     label: "↔ BOTH" },
            ].map(({ value, label }) => (
              <button
                key={value}
                onClick={() => setDirection(value)}
                style={{
                  flex:        1,
                  padding:     "6px",
                  fontFamily:  "var(--font-mono)",
                  fontSize:    "0.65rem",
                  letterSpacing: "0.06em",
                  cursor:      "pointer",
                  border:      "none",
                  transition:  "all 0.12s",
                  background:  direction === value ? "var(--accent-amber)" : "var(--bg-elevated)",
                  color:       direction === value ? "#000" : "var(--text-secondary)",
                  fontWeight:  direction === value ? 700 : 400,
                }}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>DEPTH</label>
          <div style={{ display: "flex", gap: "4px" }}>
            {DEPTHS.map((d) => (
              <button
                key={d}
                onClick={() => setDepth(d)}
                style={{
                  flex:        1,
                  padding:     "6px",
                  fontFamily:  "var(--font-mono)",
                  fontSize:    "0.813rem",
                  fontWeight:  700,
                  cursor:      "pointer",
                  border:      "1px solid var(--border-normal)",
                  borderRadius: "2px",
                  transition:  "all 0.12s",
                  background:  depth === d ? "var(--accent-amber)" : "var(--bg-elevated)",
                  color:       depth === d ? "#000" : "var(--text-secondary)",
                }}
              >
                {d}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>MIN ETH</label>
          <input
            type="number"
            value={minEth}
            onChange={(e) => setMinEth(e.target.value)}
            step="0.01" min="0"
            style={{
              width:        "100%",
              background:   "var(--bg-input)",
              border:       "1px solid var(--border-normal)",
              color:        "var(--text-primary)",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              borderRadius: "2px",
              padding:      "7px 10px",
              outline:      "none",
              boxSizing:    "border-box",
            }}
          />
          <div style={{ color: "var(--text-dim)", fontSize: "0.63rem", marginTop: "4px", lineHeight: 1.4 }}>
            Filters qualifying native transfers; use fetch scope below to reduce records requested.
          </div>
        </div>

        {/* NEW: Feature3(USD trace) — optional USD threshold; blank = ETH-only (unchanged behavior) */}
        <div>
          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>MIN USD (optional)</label>
          <input
            type="number"
            value={minUsd}
            onChange={(e) => setMinUsd(e.target.value)}
            step="1" min="0"
            placeholder="e.g. 10000"
            style={{
              width:        "100%",
              background:   "var(--bg-input)",
              border:       "1px solid var(--border-normal)",
              color:        "var(--text-primary)",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              borderRadius: "2px",
              padding:      "7px 10px",
              outline:      "none",
              boxSizing:    "border-box",
            }}
          />
        </div>

        <div style={{ borderTop: "1px solid var(--border-normal)", paddingTop: "12px" }}>
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", marginBottom: "4px" }}>
            FETCH SCOPE (OPTIONAL)
          </div>
          <div style={{ color: "var(--text-dim)", fontSize: "0.65rem", marginBottom: "9px", lineHeight: 1.4 }}>
            Blank bounds scan full history; blank seed cap is unlimited. The cap applies separately to each transaction type.
          </div>
          {[
            { label: "START BLOCK", value: startBlock, setter: setStartBlock, placeholder: "0" },
            { label: "END BLOCK", value: endBlock, setter: setEndBlock, placeholder: "latest" },
            { label: "SEED CAP / TX TYPE", value: seedRecordCap, setter: setSeedRecordCap, placeholder: "unlimited" },
          ].map(({ label, value, setter, placeholder }) => (
            <div key={label} style={{ marginBottom: "9px" }}>
              <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", color: "var(--text-secondary)", letterSpacing: "0.06em", display: "block", marginBottom: "4px" }}>
                {label}
              </label>
              <input
                type="number"
                min="0"
                step="1"
                value={value}
                placeholder={placeholder}
                onChange={(e) => setter(e.target.value)}
                style={{
                  width: "100%", background: "var(--bg-input)",
                  border: "1px solid var(--border-normal)",
                  color: "var(--text-primary)", fontFamily: "var(--font-mono)",
                  fontSize: "var(--text-xs)", borderRadius: "2px",
                  padding: "7px 10px", outline: "none", boxSizing: "border-box",
                }}
              />
            </div>
          ))}
          <label style={{
            display: "flex", alignItems: "center", gap: "7px",
            color: "var(--text-secondary)", fontSize: "0.68rem",
            fontFamily: "var(--font-mono)", cursor: "pointer",
          }}>
            <input
              type="checkbox"
              checked={traceTokens}
              onChange={(e) => setTraceTokens(e.target.checked)}
            />
            FETCH ERC-20 HISTORY
          </label>
          <div style={{ color: "var(--text-dim)", fontSize: "0.63rem", marginTop: "4px", lineHeight: 1.4 }}>
            Off skips token requests and token follow-through.
          </div>
        </div>

        <div>
          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>CHAIN</label>
          <select
            value={chain}
            onChange={(e) => setChain(e.target.value)}
            style={{
              width:        "100%",
              background:   "var(--bg-input)",
              border:       "1px solid var(--border-normal)",
              color:        "var(--text-primary)",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              borderRadius: "2px",
              padding:      "7px 10px",
              outline:      "none",
              boxSizing:    "border-box",
              cursor:       "pointer",
            }}
          >
            {CHAINS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>

        <button
          onClick={handleRun}
          disabled={!canRun}
          style={{
            width:        "100%",
            padding:      "9px",
            borderRadius: "2px",
            fontFamily:   "var(--font-mono)",
            fontSize:     "var(--text-xs)",
            letterSpacing: "0.1em",
            fontWeight:   700,
            background:   canRun ? "var(--accent-amber)" : "var(--bg-elevated)",
            color:        canRun ? "#000" : "var(--text-dim)",
            border:       "none",
            cursor:       canRun ? "pointer" : "not-allowed",
            transition:   "all 0.15s",
          }}
          onMouseEnter={(e) => { if (canRun) e.currentTarget.style.background = "#d4870e"; }}
          onMouseLeave={(e) => { if (canRun) e.currentTarget.style.background = "var(--accent-amber)"; }}
        >
          {streaming && bothPhase === "forward"  ? "TRACING FWD…"
         : streaming && bothPhase === "backward" ? "TRACING BACK…"
         : streaming                             ? "TRACING…"
         : direction === "both"                  ? "RUN BOTH"
         : "RUN TRACE"}
        </button>

        {streaming && jobId && (
          <button
            onClick={handleCancel}
            style={{
              width:        "100%",
              padding:      "6px",
              borderRadius: "2px",
              fontFamily:   "var(--font-mono)",
              fontSize:     "0.65rem",
              letterSpacing: "0.08em",
              fontWeight:   700,
              background:   "rgba(229,57,53,0.08)",
              color:        "var(--accent-red)",
              border:       "1px solid rgba(229,57,53,0.3)",
              cursor:       "pointer",
            }}
          >
            ✕ CANCEL
          </button>
        )}

        {streamDone && streamStatus === "cancelled" && (
          <div style={{
            fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--accent-amber)",
            background: "rgba(232,152,32,0.06)", border: "1px solid rgba(232,152,32,0.25)",
            borderRadius: "2px", padding: "6px 8px",
          }}>
            Trace cancelled — re-run above
          </div>
        )}

        {error && (
          <div style={{
            fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--accent-red)",
            background: "rgba(229,57,53,0.07)", border: "1px solid rgba(229,57,53,0.3)",
            borderRadius: "2px", padding: "6px 8px",
          }}>
            {error}
          </div>
        )}

        {edges.length > 0 && (
          <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "10px 12px", display: "flex", flexDirection: "column", gap: "6px" }}>
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.12em", color: "var(--text-secondary)", marginBottom: "4px" }}>GRAPH STATS</div>
            {[
              { label: "Edges",        value: edges.length },
              { label: "Unique nodes", value: new Set(edges.flatMap((e) => [e.from, e.to])).size },
              { label: "Total ETH",    value: edges.reduce((s, e) => s + (parseFloat(e.weight) || 0), 0).toFixed(4) },
            ].map(({ label, value }) => (
              <div key={label} style={{ display: "flex", justifyContent: "space-between" }}>
                <span style={{ fontFamily: "var(--font-ui)", fontSize: "0.65rem", color: "var(--text-secondary)" }}>{label}</span>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-primary)" }}>{value}</span>
              </div>
            ))}
          </div>
        )}

        {restoredFrom && (
          <div style={{
            background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
            borderRadius: "2px", padding: "8px 10px", display: "flex", flexDirection: "column", gap: "6px",
          }}>
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)" }}>
              {restoredFrom.fromCase ? "↻ Restored from case" : "↻ Restored from previous session"}
              {restoredFrom.completedAt && (
                <span style={{ display: "block", color: "var(--text-dim)", marginTop: "2px" }}>
                  {new Date(restoredFrom.completedAt).toLocaleString()}
                </span>
              )}
            </div>
            <button
              onClick={() => {
                clearLastTrace();
                setRestoredFrom(null); setEdges([]); setTraceNodes([]); setLogLines([]); setStreamDone(false);
                handleRun();
              }}
              style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.06em", color: "var(--text-secondary)", background: "none", border: "none", cursor: "pointer", textAlign: "left", textDecoration: "underline" }}
            >
              Run new trace to replace
            </button>
          </div>
        )}

        {/* NEW: SaveToCase — explicit save of the displayed trace into a case.
            Visible only with a completed trace to save (same gate as stats). */}
        {streamDone && edges.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            {!saveOpen ? (
              <button
                onClick={openSavePanel}
                style={{
                  width: "100%", padding: "8px", borderRadius: "2px",
                  fontFamily: "var(--font-mono)", fontSize: "0.65rem", letterSpacing: "0.08em",
                  fontWeight: 700,
                  background: saved ? "rgba(20,83,45,0.3)" : "var(--bg-elevated)",
                  color: saved ? "#22C55E" : "var(--text-secondary)",
                  border: `1px solid ${saved ? "#166534" : "var(--border-normal)"}`,
                  cursor: "pointer", transition: "all 0.15s",
                }}
                onMouseEnter={(e) => { if (!saved) e.currentTarget.style.borderColor = "var(--border-bright)"; }}
                onMouseLeave={(e) => { if (!saved) e.currentTarget.style.borderColor = "var(--border-normal)"; }}
              >
                {saved ? "Saved to case ✓" : "⤓ SAVE TO CASE"}
              </button>
            ) : (
              <div style={{
                background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
                borderRadius: "2px", padding: "10px 12px", display: "flex", flexDirection: "column", gap: "8px",
              }}>
                <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.1em", color: "var(--text-secondary)" }}>
                  SAVE TRACE TO CASE
                </div>

                {saveCasesLoading ? (
                  <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.65rem", color: "var(--text-dim)" }} className="animate-pulse">
                    Loading cases…
                  </div>
                ) : (
                  <select
                    value={saveTargetId}
                    onChange={(e) => { setSaveTargetId(e.target.value); setSaveError(null); }}
                    style={{
                      width: "100%", background: "var(--bg-input)", border: "1px solid var(--border-normal)",
                      color: "var(--text-primary)", fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)",
                      borderRadius: "2px", padding: "7px 10px", outline: "none", boxSizing: "border-box", cursor: "pointer",
                    }}
                  >
                    <option value="">Select a case…</option>
                    {saveCases.map((c) => (
                      <option key={c.id} value={c.id}>{c.title} ({c.status})</option>
                    ))}
                    <option value="__new__">+ New case</option>
                  </select>
                )}

                {saveTargetId === "__new__" && (
                  <input
                    type="text"
                    value={newCaseTitle}
                    onChange={(e) => setNewCaseTitle(e.target.value)}
                    placeholder="New case title"
                    autoFocus
                    style={{
                      width: "100%", background: "var(--bg-input)", border: "1px solid var(--border-normal)",
                      color: "var(--text-primary)", fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)",
                      borderRadius: "2px", padding: "7px 10px", outline: "none", boxSizing: "border-box",
                    }}
                  />
                )}

                {saveError && (
                  <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.65rem", color: "var(--accent-red)" }}>
                    {saveError}
                  </div>
                )}

                <div style={{ display: "flex", gap: "6px" }}>
                  <button
                    onClick={handleSaveToCase}
                    disabled={saving}
                    style={{
                      flex: 1, padding: "7px", borderRadius: "2px",
                      fontFamily: "var(--font-mono)", fontSize: "0.65rem", letterSpacing: "0.08em", fontWeight: 700,
                      background: saving ? "var(--bg-elevated)" : "var(--accent-amber)",
                      color: saving ? "var(--text-dim)" : "#000",
                      border: "none", cursor: saving ? "not-allowed" : "pointer",
                    }}
                  >
                    {saving ? "SAVING…" : "CONFIRM"}
                  </button>
                  <button
                    onClick={() => { setSaveOpen(false); setSaveError(null); }}
                    style={{
                      padding: "7px 10px", borderRadius: "2px",
                      fontFamily: "var(--font-mono)", fontSize: "0.65rem", letterSpacing: "0.06em",
                      background: "none", color: "var(--text-secondary)",
                      border: "1px solid var(--border-normal)", cursor: "pointer",
                    }}
                  >
                    CANCEL
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      </CollapsiblePane>

      {/* Main content */}
      <div className="flex-1 overflow-y-auto p-6 space-y-4">
        {!streaming && !streamDone && !jobId && (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", height: "100%", color: "var(--text-dim)" }}>
            <NetworkIcon size={48} />
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", letterSpacing: "0.08em", marginTop: "16px" }}>
              Configure parameters and run a trace.
            </div>
          </div>
        )}

        {/* Live terminal — visible only while the trace is running */}
        {streaming && jobId && (
          <TraceTerminal
            url={`/api/trace/stream/${jobId}`}
            active={streaming}
            onDone={stableHandleDone}
            onLines={setLogLines}
          />
        )}

        {/* Toggle — right-aligned, appears only after trace completes with results */}
        {showToggle && (
          <div style={{ display: "flex", justifyContent: "flex-end" }}>
            <div style={{ display: "inline-flex", border: "1px solid var(--border-normal)", borderRadius: "2px", overflow: "hidden" }}>
              {[
                { id: "graph", label: "GRAPH", Icon: GraphIcon },
                { id: "logs",  label: "LOGS",  Icon: TerminalIcon },
              ].map(({ id, label, Icon }, idx) => (
                <button
                  key={id}
                  onClick={() => setView(id)}
                  style={{
                    display:      "flex",
                    alignItems:   "center",
                    gap:          "6px",
                    padding:      "5px 12px",
                    fontFamily:   "var(--font-mono)",
                    fontSize:     "0.60rem",
                    letterSpacing: "0.1em",
                    cursor:       "pointer",
                    border:       "none",
                    borderLeft:   idx > 0 ? "1px solid var(--border-normal)" : "none",
                    transition:   "all 0.12s",
                    background:   view === id ? "var(--accent-amber)" : "var(--bg-elevated)",
                    color:        view === id ? "#000" : "var(--text-secondary)",
                    fontWeight:   view === id ? 700 : 400,
                  }}
                >
                  <Icon />
                  {label}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Graph or raw logs — switches on toggle; only shown after streaming ends */}
        {(streamDone || edges.length > 0) && (
          <>
          <TokenTriagePanel triage={tokenTriage} />
          {view === "logs" && showToggle
            ? <LogPanel lines={logLines} />
            // Only blank to "Loading" when we have NOTHING to show yet (initial
            // forward fetch). Once edges exist, keep rendering them while a
            // second phase (backward leg / context-menu merge) loads in — a
            // slow backward trace must not hide the forward graph.
            : edgesLoading && edges.length === 0
              ? <div className="text-slate-400 text-sm animate-pulse">Loading graph data…</div>
              : edges.length === 0
                ? <div className="text-slate-400 text-sm">
                    No edges found — this trace produced an empty graph
                    (no transfers met the minimum threshold).
                  </div>
                : <div style={{ position: "relative" }}>
                    {edgesLoading && (
                      <div style={{
                        position: "absolute", top: 8, right: 8, zIndex: 5,
                        fontFamily: "var(--font-mono)", fontSize: "0.6rem", letterSpacing: "0.06em",
                        color: "var(--accent-amber)", background: "rgba(232,152,32,0.08)",
                        border: "1px solid rgba(232,152,32,0.3)", borderRadius: "2px", padding: "4px 8px",
                      }} className="animate-pulse">
                        ⟳ {bothPhase === "backward" ? "merging backward…" : "merging…"}
                      </div>
                    )}
                    <TraceGraph
                      edges={keyedEdges}
                      nodes={traceNodes}
                      seedAddress={graphSeed || address.trim()}
                      direction={direction}
                      chain={chain}
                      depth={depth}
                      onNodeClick={(addr) => onInvestigate?.(addr, chain)}
                      onTrace={handleTraceFrom}
                      labels={labels}
                      setLabels={setLabels}
                      onInvestigate={onInvestigate}
                      imagesRestore={imagesRestore}
                      onImagesChange={(imgs) => { imagesRef.current = imgs; }}
                      hiddenNodes={hiddenNodes}
                      hiddenEdges={hiddenEdges}
                      onToggleNodeHidden={toggleNodeHidden}
                      onPruneBranch={pruneBranch}
                      onToggleEdgeHidden={toggleEdgeHidden}
                      onRestoreHidden={restoreAllHidden}
                      hoverHighlightAddr={nodeListHover}
                    />
                  </div>
          }
          </>
        )}

        {/* Edge table + node list — below both toggle states.
            NEW: PhasePanes — each is individually collapsible to a strip. */}
        {edges.length > 0 && (
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(0, 1fr)", gap: 12, alignItems: "start" }}>
            <CollapsiblePane
              title="EDGE LIST"
              summary={`${keyedEdges.length} edges${hiddenEdges.size ? ` · ${hiddenEdges.size} hidden` : ""}`}
              open={panes.edgeTable}
              onToggle={() => togglePane("edgeTable")}
            >
              <EdgeTable
                edges={keyedEdges}
                onInvestigate={onInvestigate}
                traceSegments={traceSegments}
                activeSegmentFilter={activeSegmentFilter}
                setActiveSegmentFilter={setActiveSegmentFilter}
                hiddenEdges={hiddenEdges}
                onToggleEdge={toggleEdgeHidden}
                onHideEdges={hideEdgeKeys}
                onShowEdges={showEdgeKeys}
              />
            </CollapsiblePane>
            <CollapsiblePane
              title="NODE LIST"
              summary={`${new Set(keyedEdges.flatMap((e) => [e.from, e.to])).size} nodes${hiddenNodes.size ? ` · ${hiddenNodes.size} hidden` : ""}`}
              open={panes.nodeList}
              onToggle={() => togglePane("nodeList")}
            >
              <NodeListPanel
                edges={keyedEdges}
                nodes={traceNodes}
                seed={graphSeed || address.trim()}
                hiddenNodes={hiddenNodes}
                hiddenEdges={hiddenEdges}
                onToggleNode={toggleNodeHidden}
                onPruneBranch={pruneBranch}
                onInvestigate={onInvestigate}
                onHover={setNodeListHover}
              />
            </CollapsiblePane>
          </div>
        )}
      </div>
    </div>
  );
}

// ── TraceTerminal ─────────────────────────────────────────────────────────────
// Replaces LiveStream for the Trace tab so lines can be lifted to the parent
// for use in the raw-logs view. Visual is identical to LiveStream.
function TraceTerminal({ url, active, onDone, onLines }) {
  const [lines, setLines] = useState([]);
  const [done, setDone] = useState(false);
  const [status, setStatus] = useState(null);
  const [copied, setCopied] = useState(false);
  const bottomRef = useRef(null);
  const linesRef = useRef([]); // kept in sync with lines state; avoids stale closures

  const handleCopy = async () => {
    const fullText = lines.join('\n');
    try {
      await navigator.clipboard.writeText(fullText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      const textarea = document.createElement('textarea');
      textarea.value = fullText;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  useEffect(() => {
    if (!active || !url) return;
    linesRef.current = [];
    setLines([]);
    setDone(false);
    setStatus(null);

    const es = new EventSource(url);

    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.line !== undefined) {
          linesRef.current = [...linesRef.current, msg.line];
          setLines([...linesRef.current]);
          onLines?.(linesRef.current);
        }
        if (msg.done) {
          setDone(true);
          setStatus(msg.status);
          onDone?.({ status: msg.status });
          es.close();
        }
      } catch {}
    };

    es.onerror = () => {
      setDone(true);
      setStatus("error");
      onDone?.({ status: "error" });
      es.close();
    };

    return () => es.close();
  }, [url, active]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [lines]);

  if (!active) return null;

  return (
    <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600">
        <div className="flex gap-1.5">
          <span className="w-3 h-3 rounded-full bg-red-500/60" />
          <span className="w-3 h-3 rounded-full bg-yellow-500/60" />
          <span className="w-3 h-3 rounded-full bg-green-500/60" />
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            {!done && <span className="w-2 h-2 rounded-full bg-green-400 animate-pulse" />}
            {!done ? "Running…" : (
              status === "cancelled"
                ? <span className="text-slate-400">Cancelled</span>
                : <span className={status === "done" ? "text-green-400" : "text-red-400"}>
                    {status === "done" ? "Completed" : "Error"}
                  </span>
            )}
          </div>
          {lines.length > 0 && (
            <button
              onClick={handleCopy}
              style={{
                fontSize:     '11px',
                fontFamily:   'monospace',
                padding:      '1px 8px',
                border:       `1px solid ${copied ? '#166534' : '#475569'}`,
                borderRadius: '3px',
                background:   copied ? 'rgba(20,83,45,0.3)' : 'transparent',
                color:        copied ? '#22C55E' : '#64748B',
                cursor:       'pointer',
                transition:   'all 0.15s',
              }}
              onMouseEnter={e => {
                if (!copied) {
                  e.target.style.borderColor = '#94A3B8';
                  e.target.style.color = '#CBD5E1';
                }
              }}
              onMouseLeave={e => {
                if (!copied) {
                  e.target.style.borderColor = '#475569';
                  e.target.style.color = '#64748B';
                }
              }}
            >
              {copied ? 'Copied!' : 'Copy'}
            </button>
          )}
        </div>
      </div>
      <div
        className="overflow-y-auto p-4 space-y-0.5 font-mono text-xs"
        style={{ height: "420px", background: "#060a14" }}
      >
        {lines.length === 0 && (
          <div className="text-slate-400 animate-pulse">Waiting for output…</div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={`terminal-line ${colorLine(line)}`}>{line || " "}</div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="px-4 py-1.5 bg-navy-800 border-t border-navy-600 text-xs text-slate-400 flex justify-between">
        <span>{lines.length} lines</span>
        {done && (
          status === "cancelled"
            ? <span className="text-slate-400">Cancelled</span>
            : <span className={status === "done" ? "text-green-500" : "text-red-500"}>
                {status === "done" ? "Exit 0" : "Non-zero exit"}
              </span>
        )}
      </div>
    </div>
  );
}

// ── LogPanel ──────────────────────────────────────────────────────────────────
// Static scrollable terminal showing the full captured trace log.
// Height is sized to approximately match TraceGraph so layout does not shift.
function LogPanel({ lines }) {
  const [copied, setCopied] = useState(false);
  const bottomRef = useRef(null);

  const handleCopy = async () => {
    const fullText = lines.join('\n');
    try {
      await navigator.clipboard.writeText(fullText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      const textarea = document.createElement('textarea');
      textarea.value = fullText;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "instant" });
  }, []);

  return (
    <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600">
        <div className="flex gap-1.5">
          <span className="w-3 h-3 rounded-full bg-red-500/60" />
          <span className="w-3 h-3 rounded-full bg-yellow-500/60" />
          <span className="w-3 h-3 rounded-full bg-green-500/60" />
        </div>
        <div className="flex items-center gap-2">
          <div className="text-xs text-slate-400">Trace log</div>
          {lines.length > 0 && (
            <button
              onClick={handleCopy}
              style={{
                fontSize:     '11px',
                fontFamily:   'monospace',
                padding:      '1px 8px',
                border:       `1px solid ${copied ? '#166534' : '#475569'}`,
                borderRadius: '3px',
                background:   copied ? 'rgba(20,83,45,0.3)' : 'transparent',
                color:        copied ? '#22C55E' : '#64748B',
                cursor:       'pointer',
                transition:   'all 0.15s',
              }}
              onMouseEnter={e => {
                if (!copied) {
                  e.target.style.borderColor = '#94A3B8';
                  e.target.style.color = '#CBD5E1';
                }
              }}
              onMouseLeave={e => {
                if (!copied) {
                  e.target.style.borderColor = '#475569';
                  e.target.style.color = '#64748B';
                }
              }}
            >
              {copied ? 'Copied!' : 'Copy'}
            </button>
          )}
        </div>
      </div>
      <div
        className="overflow-y-auto p-4 space-y-0.5 font-mono text-xs"
        style={{ height: "536px", background: "#060a14" }}
      >
        {lines.length === 0 && (
          <div className="text-slate-400">No log output captured.</div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={`terminal-line ${colorLine(line)}`}>{line || " "}</div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="px-4 py-1.5 bg-navy-800 border-t border-navy-600 text-xs text-slate-400">
        <span>{lines.length} lines</span>
      </div>
    </div>
  );
}

// ── EdgeTable ─────────────────────────────────────────────────────────────────
// ENHANCEMENT (segment filter): a friendly label for a trace-segment button.
function segmentLabel(seg) {
  const short = `${seg.seed.slice(0, 6)}…${seg.seed.slice(-4)}`;
  const dirLabel = seg.dir === "both" ? "↔ both"
                 : seg.dir === "forward" ? "→ fwd"
                 : "← back";
  return `${short} (${dirLabel}, ${seg.edgeCount})`;
}

function EdgeTable({ edges, onInvestigate, traceSegments = [], activeSegmentFilter = null,
                     setActiveSegmentFilter = () => {},
                     hiddenEdges = new Set(), onToggleEdge = () => {},
                     onHideEdges = () => {}, onShowEdges = () => {} }) {
  const [sortKey, setSortKey] = useState("weight");
  const [sortDir, setSortDir] = useState(-1);
  // NEW: VisibilityWorkspace — bulk visibility ops (act on the current segment-filtered view)
  const [bulkEth, setBulkEth] = useState("");

  // ENHANCEMENT (segment filter): isolate a single trace run's edges when active.
  const segmentFiltered = activeSegmentFilter
    ? edges.filter(e => (e.segmentSeed || "") === activeSegmentFilter)
    : edges;

  const sorted = [...segmentFiltered].sort((a, b) => {
    const av = parseFloat(a[sortKey]) || 0;
    const bv = parseFloat(b[sortKey]) || 0;
    return sortDir * (bv - av);
  });

  function toggleSort(key) {
    if (sortKey === key) setSortDir((d) => -d);
    else { setSortKey(key); setSortDir(-1); }
  }

  const thStyle = {
    fontFamily:    "var(--font-mono)",
    fontSize:      "0.60rem",
    letterSpacing: "0.1em",
    color:         "var(--text-secondary)",
    padding:       "7px 10px",
    textAlign:     "left",
    fontWeight:    600,
    userSelect:    "none",
    cursor:        "pointer",
    background:    "var(--bg-elevated)",
    borderBottom:  "1px solid var(--border-normal)",
  };

  // NEW: VisibilityWorkspace — bulk visibility op button style
  const bulkBtnStyle = {
    padding: "3px 8px", borderRadius: 2, cursor: "pointer",
    fontFamily: "var(--font-mono)", fontSize: "0.55rem", letterSpacing: "0.05em",
    background: "transparent", border: "1px solid var(--border-normal)",
    color: "var(--text-secondary)",
  };

  const Th = ({ col, label }) => (
    <th onClick={() => toggleSort(col)} style={thStyle}>
      {label}
      <span style={{ marginLeft: "3px", color: sortKey === col ? "var(--accent-amber)" : "var(--border-bright)" }}>
        {sortKey === col ? (sortDir === -1 ? "↓" : "↑") : "↕"}
      </span>
    </th>
  );

  return (
    <div style={{ background: "var(--bg-card)", border: "1px solid var(--border-normal)", borderRadius: "2px", overflow: "hidden" }}>
      <div style={{
        padding:        "8px 12px",
        borderBottom:   "1px solid var(--border-dim)",
        display:        "flex",
        alignItems:     "center",
        justifyContent: "space-between",
        flexWrap:       "wrap",
        gap:            8,
      }}>
        <span style={{
          fontFamily: "var(--font-mono)", fontSize: "0.60rem",
          letterSpacing: "0.12em", color: "var(--text-secondary)",
        }}>
          EDGE LIST — {sorted.length}{activeSegmentFilter ? ` OF ${edges.length}` : ""} HOPS{(() => {
            const n = segmentFiltered.filter((e) => hiddenEdges.has(e._visKey)).length;
            return n > 0 ? ` · ${n} HIDDEN` : "";
          })()}
        </span>

        {/* NEW: VisibilityWorkspace — bulk visibility ops (act on the current segment-filtered view) */}
        <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
          <input
            value={bulkEth}
            onChange={(e) => setBulkEth(e.target.value)}
            placeholder="ETH"
            style={{ width: 52, padding: "2px 6px", fontFamily: "var(--font-mono)", fontSize: "0.55rem",
                     background: "transparent", border: "1px solid var(--border-normal)",
                     borderRadius: 2, color: "var(--text-primary)" }}
          />
          <button onClick={() => {
            const t = parseFloat(bulkEth);
            if (!Number.isFinite(t)) return;
            onHideEdges(segmentFiltered.filter(e => (parseFloat(e.weight) || 0) < t).map(e => e._visKey));
          }} style={bulkBtnStyle}>HIDE &lt; ETH</button>
          <button onClick={() => {
            segmentFiltered.forEach(e => onToggleEdge(e._visKey));
          }} style={bulkBtnStyle}>INVERT</button>
          <button onClick={() => {
            onShowEdges(segmentFiltered.map(e => e._visKey));
          }} style={bulkBtnStyle} title="Restore all transactions in the current view (node hides and other segments unaffected)">RESTORE ALL</button>
        </div>

        {traceSegments.length > 1 && (
          <div style={{ display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
            <button
              onClick={() => setActiveSegmentFilter(null)}
              style={{
                padding: "3px 9px", borderRadius: 2, cursor: "pointer",
                fontFamily: "var(--font-mono)", fontSize: "0.55rem", letterSpacing: "0.05em",
                background: !activeSegmentFilter ? "rgba(232,152,32,0.12)" : "transparent",
                border: `1px solid ${!activeSegmentFilter ? "var(--accent-amber)" : "var(--border-normal)"}`,
                color: !activeSegmentFilter ? "var(--accent-amber)" : "var(--text-secondary)",
              }}
            >
              ALL SEGMENTS
            </button>
            {traceSegments.map(seg => (
              <button
                key={`${seg.seed}-${seg.dir}`}
                onClick={() => setActiveSegmentFilter(
                  activeSegmentFilter === seg.seed ? null : seg.seed
                )}
                title={seg.seed}
                style={{
                  padding: "3px 9px", borderRadius: 2, cursor: "pointer",
                  fontFamily: "var(--font-mono)", fontSize: "0.55rem", letterSpacing: "0.03em",
                  background: activeSegmentFilter === seg.seed ? "rgba(232,152,32,0.12)" : "transparent",
                  border: `1px solid ${activeSegmentFilter === seg.seed ? "var(--accent-amber)" : "var(--border-normal)"}`,
                  color: activeSegmentFilter === seg.seed ? "var(--accent-amber)" : "var(--text-secondary)",
                }}
                onMouseEnter={(e) => {
                  if (activeSegmentFilter !== seg.seed) e.currentTarget.style.color = "var(--text-primary, #E2E8F0)";
                }}
                onMouseLeave={(e) => {
                  if (activeSegmentFilter !== seg.seed) e.currentTarget.style.color = "var(--text-secondary)";
                }}
              >
                {segmentLabel(seg)}
              </button>
            ))}
          </div>
        )}
      </div>
      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th style={{ ...thStyle, cursor: "default", width: 34 }} title="Visibility" />
              <Th col="from" label="FROM" />
              <Th col="to"   label="TO"   />
              <Th col="weight" label="ETH" />
            </tr>
          </thead>
          <tbody>
            {sorted.map((edge, i) => {
              const hidden = hiddenEdges.has(edge._visKey);
              return (
              <tr
                key={i}
                style={{ borderBottom: "1px solid var(--border-dim)", opacity: hidden ? 0.35 : 1 }}
                onMouseEnter={(e) => { e.currentTarget.style.background = "rgba(232,152,32,0.03)"; }}
                onMouseLeave={(e) => { e.currentTarget.style.background = ""; }}
              >
                <td style={{ padding: "7px 6px 7px 10px", width: 34 }}>
                  <button
                    onClick={() => onToggleEdge(edge._visKey)}
                    title={hidden ? "Show this transaction in the graph" : "Hide this transaction from the graph"}
                    style={{ background: "none", border: "none", cursor: "pointer", fontSize: "0.7rem",
                             color: hidden ? "var(--text-secondary)" : "var(--accent-cyan)", padding: 0 }}
                  >
                    {hidden ? "◌" : "◉"}
                  </button>
                </td>
                <td style={{ padding: "7px 10px" }}>
                  <CopyAddress address={edge.from}>
                    <button
                      onClick={() => onInvestigate?.(edge.from, chain)}
                      style={{
                        fontFamily:   "var(--font-mono)",
                        fontSize:     "var(--text-xs)",
                        letterSpacing: "0.02em",
                        color:        "var(--text-secondary)",
                        background:   "none",
                        border:       "none",
                        cursor:       "pointer",
                        padding:      0,
                      }}
                      onMouseEnter={(e) => { e.currentTarget.style.color = "var(--accent-cyan)"; e.currentTarget.style.textDecoration = "underline"; }}
                      onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-secondary)"; e.currentTarget.style.textDecoration = "none"; }}
                      title={edge.from}
                    >
                      {edge.from?.slice(0, 8)}·····{edge.from?.slice(-6)}
                    </button>
                  </CopyAddress>
                </td>
                <td style={{ padding: "7px 10px" }}>
                  <CopyAddress address={edge.to}>
                    <button
                      onClick={() => onInvestigate?.(edge.to, chain)}
                      style={{
                        fontFamily:   "var(--font-mono)",
                        fontSize:     "var(--text-xs)",
                        letterSpacing: "0.02em",
                        color:        "var(--text-secondary)",
                        background:   "none",
                        border:       "none",
                        cursor:       "pointer",
                        padding:      0,
                      }}
                      onMouseEnter={(e) => { e.currentTarget.style.color = "var(--accent-cyan)"; e.currentTarget.style.textDecoration = "underline"; }}
                      onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-secondary)"; e.currentTarget.style.textDecoration = "none"; }}
                      title={edge.to}
                    >
                      {edge.to?.slice(0, 8)}·····{edge.to?.slice(-6)}
                    </button>
                  </CopyAddress>
                </td>
                <td style={{ padding: "7px 10px", fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--accent-cyan)", letterSpacing: "0.02em" }}>
                  {parseFloat(edge.weight).toFixed(5)}
                </td>
              </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
