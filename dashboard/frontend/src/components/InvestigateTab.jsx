import { useState, useEffect, useRef } from "react";
import LiveStream from "./LiveStream.jsx";
import ScoreCard from "./ScoreCard.jsx";
import LabelButton from "./LabelButton.jsx";
import { SearchIcon } from "./Icons.jsx";
import { fetchServerState, pushServerState } from "./graph/stateSync.js";
// NEW: InvestigateIntelPanel — shared node-intelligence panel, embedded here
// and fed by the Phase-6 investigation_summary.json.
import InvestigateIntelPanel from "./InvestigateIntelPanel.jsx";
// NEW: PhasePanes — phase-aware collapsible workspace (setup/running/results)
import CollapsiblePane from "./panes/CollapsiblePane.jsx";
import usePhasePanes from "./panes/usePhasePanes.js";

const CHAINS = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];

// NEW: PhasePanes — Investigate is report-first: once results land, the form
// rails away and the console collapses to a strip (last line still visible)
// so ScoreCard + intel panel dominate. Manual toggles persist per phase.
const INVESTIGATE_PANE_DEFAULTS = {
  setup:   { form: true,  console: true },
  running: { form: false, console: true },
  results: { form: false, console: false },
};

const PRIORITY_COLOR = {
  CRITICAL: { bg: "rgba(229,57,53,0.15)",  color: "#ef9a9a", border: "rgba(229,57,53,0.4)" },
  HIGH:     { bg: "rgba(229,57,53,0.1)",   color: "#ef9a9a", border: "rgba(229,57,53,0.3)" },
  ELEVATED: { bg: "rgba(249,115,22,0.1)",  color: "#ffcc80", border: "rgba(249,115,22,0.3)" },
  REVIEW:   { bg: "rgba(234,179,8,0.1)",   color: "#fff176", border: "rgba(234,179,8,0.3)"  },
  LOW:      { bg: "rgba(16,185,129,0.08)", color: "#80cbc4", border: "rgba(16,185,129,0.3)" },
};

const HISTORY_KEY = "inv_history";
const HISTORY_STATE_KEY = "investigate_history"; // NEW: ServerSideState — server-backed key

function loadHistory() {
  try { return JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]"); } catch { return []; }
}
function saveHistory(e) {
  try { localStorage.setItem(HISTORY_KEY, JSON.stringify(e)); } catch {}
}

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test(addr.trim());
}

function relativeTime(ts) {
  if (!ts) return "—";
  const diff = Date.now() - ts, mins = Math.floor(diff / 60000);
  if (mins < 1)  return "now";
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24)  return `${hrs}h`;
  return new Date(ts).toLocaleDateString();
}

const inputStyle = {
  width:        "100%",
  background:   "var(--bg-input)",
  border:       "1px solid var(--border-normal)",
  color:        "var(--text-primary)",
  fontFamily:   "var(--font-mono)",
  fontSize:     "var(--text-xs)",
  borderRadius: "2px",
  padding:      "7px 10px",
  outline:      "none",
  transition:   "border-color 0.12s",
  boxSizing:    "border-box",
};

export default function InvestigateTab({ job, onJobStart, prefillAddress, prefillChain = null, autoRunPrefill = true, onConsumed, onTrace, lines = [], onLinesUpdate, onLabelAddress }) {
  const [address,      setAddress]      = useState(() => job?.address ?? "");
  const [chain,        setChain]        = useState(() => job?.chain   ?? "ethereum");
  const [jobId,        setJobId]        = useState(() => job?.jobId   ?? null);
  const [streaming,    setStreaming]    = useState(() => !!job?.jobId);
  const [streamDone,   setStreamDone]  = useState(false);
  const [streamStatus, setStreamStatus] = useState(null);
  const [error,        setError]        = useState(null);
  const [files,        setFiles]        = useState([]);
  const [history,      setHistory]      = useState(() => loadHistory());
  const skipNextHistoryPushRef = useRef(true); // NEW: ServerSideState — true while the pending `history` value originated locally-only or from the server (not worth pushing back)

  useEffect(() => { saveHistory(history); }, [history]);

  // NEW: ServerSideState — hydrate from localStorage happens synchronously
  // above (unchanged UX / no loading flash). Once mounted, reconcile against
  // the server copy (source of truth for durability); if the server has a
  // record, it wins and localStorage is brought back in sync. If the server
  // is unreachable or empty, the local history already in state is kept as-is.
  useEffect(() => {
    let cancelled = false;
    fetchServerState(HISTORY_STATE_KEY).then((serverHistory) => {
      if (cancelled || !Array.isArray(serverHistory)) return;
      skipNextHistoryPushRef.current = true; // this value came FROM the server — no need to push it back
      setHistory(serverHistory);
    });
    return () => { cancelled = true; };
  }, []);

  // NEW: ServerSideState — push every local history change through to the
  // server (debounced). Skips the initial-mount value and the server
  // reconcile above, both of which the server already has.
  useEffect(() => {
    if (skipNextHistoryPushRef.current) { skipNextHistoryPushRef.current = false; return; }
    pushServerState(HISTORY_STATE_KEY, history);
  }, [history]);

  useEffect(() => {
    if (!prefillAddress) return;
    const trimmed = prefillAddress.trim();
    setAddress(trimmed);
    if (prefillChain) setChain(prefillChain);
    onConsumed?.();
    if (!autoRunPrefill) {
      setError("This saved row has no chain provenance. Select the correct chain before running the investigation.");
      return;
    }
    if (isValidAddress(trimmed)) handleRun(trimmed, prefillChain || chain);
  }, [prefillAddress, prefillChain, autoRunPrefill]);

  async function handleRun(addrOverride, chainOverride = chain) {
    const addr = (addrOverride !== undefined ? addrOverride : address).trim();
    const selectedChain = chainOverride || chain;
    if (!addr) { setError("Enter an address."); return; }
    if (!isValidAddress(addr)) { setError("Invalid Ethereum address (0x + 40 hex chars)."); return; }

    setError(null); setJobId(null); setStreaming(false); setStreamDone(false);
    setStreamStatus(null); onLinesUpdate?.([]); setFiles([]);
    onJobStart?.(null);

    try {
      const res  = await fetch("/api/investigate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ address: addr, chain: selectedChain }) });
      const data = await res.json();
      if (!res.ok) { setError(data.error || "Server error"); return; }
      onJobStart?.({ jobId: data.job_id, address: addr, chain: selectedChain });
      setJobId(data.job_id);
      setStreaming(true);
      setHistory((prev) => {
        const entry = { address: addr, chain: selectedChain, timestamp: Date.now(), priority: null, jobId: data.job_id, status: "running" };
        return [entry, ...prev.filter((h) => h.jobId !== data.job_id).slice(0, 9)];
      });
    } catch (e) { setError(e.message); }
  }

  async function handleCancel() {
    if (!jobId) return;
    try { await fetch(`/api/investigate/cancel/${jobId}`, { method: "POST" }); } catch {}
  }

  function handleDone({ status }) {
    setStreamDone(true); setStreamStatus(status); setStreaming(false);
    if (jobId) {
      fetch(`/api/investigate/files/${jobId}`).then((r) => r.json()).then((d) => setFiles(d.files || [])).catch(() => {});
    }
    setHistory((prev) => prev.map((h) => (h.jobId === jobId ? { ...h, status } : h)));
  }

  function handlePriority(priority) {
    if (!jobId) return;
    setHistory((prev) => prev.map((h) => (h.jobId === jobId ? { ...h, priority } : h)));
  }

  function removeHistory(e, idx) { e.stopPropagation(); setHistory((prev) => prev.filter((_, i) => i !== idx)); }

  const canRun = !streaming;

  // NEW: PhasePanes — derive the work phase; transitions apply the defaults
  // above merged with the analyst's persisted manual overrides.
  const phase = streaming ? "running" : streamDone ? "results" : "setup";
  const { panes, toggle: togglePane } = usePhasePanes("investigate", phase, INVESTIGATE_PANE_DEFAULTS);
  const formSummary = address.trim()
    ? `${address.trim().slice(0, 6)}…${address.trim().slice(-4)} · ${chain}`
    : null;
  const lastLine = lines.length ? lines[lines.length - 1] : null;

  return (
    <div style={{ height: "100%", display: "flex", overflow: "hidden" }}>

      {/* Left panel: controls + history — NEW: PhasePanes: rails away once a
          run starts so the report gets the width */}
      <CollapsiblePane
        orientation="vertical"
        title="INVESTIGATE"
        summary={formSummary}
        open={panes.form}
        onToggle={() => togglePane("form")}
      >
      <div style={{
        width:         "280px",
        flexShrink:    0,
        background:    "var(--bg-card)",
        borderRight:   "1px solid var(--border-normal)",
        display:       "flex",
        flexDirection: "column",
        overflow:      "hidden",
      }}>
        <div style={{ padding: "16px", borderBottom: "1px solid var(--border-normal)" }}>
          <div style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.60rem",
            letterSpacing: "0.12em",
            color:         "var(--text-secondary)",
            marginBottom:  "14px",
          }}>
            INVESTIGATE
          </div>

          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>
            TARGET ADDRESS
          </label>
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && canRun && handleRun()}
            placeholder="0x…"
            style={{ ...inputStyle, marginBottom: "10px", fontFamily: "var(--font-mono)" }}
            onFocus={(e) => { e.target.style.borderColor = "var(--border-bright)"; }}
            onBlur={(e)  => { e.target.style.borderColor = "var(--border-normal)"; }}
          />

          <label style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em", display: "block", marginBottom: "5px" }}>
            CHAIN
          </label>
          <select
            value={chain}
            onChange={(e) => setChain(e.target.value)}
            style={{ ...inputStyle, marginBottom: "14px", cursor: "pointer" }}
          >
            {CHAINS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>

          <button
            onClick={() => handleRun()}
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
            {streaming ? "RUNNING…" : "RUN INVESTIGATION"}
          </button>

          {streaming && jobId && (
            <button
              onClick={handleCancel}
              style={{
                width:        "100%",
                marginTop:    "8px",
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

          {error && (
            <div style={{
              marginTop:    "10px",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              color:        "var(--accent-red)",
              background:   "rgba(229,57,53,0.07)",
              border:       "1px solid rgba(229,57,53,0.3)",
              borderRadius: "2px",
              padding:      "6px 8px",
            }}>
              {error}
            </div>
          )}

          {streamDone && streamStatus === "cancelled" && (
            <div style={{
              marginTop:    "10px",
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              color:        "var(--text-secondary)",
              background:   "var(--bg-elevated)",
              border:       "1px solid var(--border-dim)",
              borderRadius: "2px",
              padding:      "6px 8px",
            }}>
              Cancelled — re-run above
            </div>
          )}

          {streamDone && address && streamStatus !== "cancelled" && (
            <button
              onClick={() => onTrace?.(address.trim())}
              style={{
                width:        "100%",
                marginTop:    "8px",
                padding:      "6px",
                borderRadius: "2px",
                fontFamily:   "var(--font-mono)",
                fontSize:     "0.65rem",
                letterSpacing: "0.08em",
                color:        "var(--text-secondary)",
                background:   "none",
                border:       "1px solid var(--border-normal)",
                cursor:       "pointer",
                transition:   "all 0.12s",
              }}
              onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-bright)"; e.currentTarget.style.color = "var(--text-primary)"; }}
              onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; e.currentTarget.style.color = "var(--text-secondary)"; }}
            >
              TRACE THIS ADDRESS →
            </button>
          )}
        </div>

        {/* History */}
        {history.length > 0 && (
          <div style={{ flex: 1, overflowY: "auto", padding: "12px" }}>
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.12em", color: "var(--text-secondary)", marginBottom: "10px" }}>
              HISTORY
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
              {history.map((h, i) => {
                const pc = h.priority ? (PRIORITY_COLOR[h.priority] || {}) : null;
                return (
                  <div key={i} style={{ position: "relative" }} className="group">
                    <button
                      onClick={() => { setAddress(h.address); setChain(h.chain); }}
                      style={{
                        width:        "100%",
                        textAlign:    "left",
                        padding:      "7px 8px",
                        paddingRight: "20px",
                        background:   "var(--bg-elevated)",
                        border:       "1px solid var(--border-dim)",
                        borderRadius: "2px",
                        cursor:       "pointer",
                        transition:   "border-color 0.12s",
                      }}
                      onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; }}
                      onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-dim)"; }}
                    >
                      <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {h.address.slice(0, 8)}·····{h.address.slice(-4)}
                      </div>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "3px", gap: "6px" }}>
                        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>{h.chain}</span>
                        <div style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                          {h.priority && pc && (
                            <span style={{
                              fontFamily:   "var(--font-mono)",
                              fontSize:     "0.58rem",
                              letterSpacing: "0.06em",
                              background:   pc.bg,
                              color:        pc.color,
                              border:       `1px solid ${pc.border}`,
                              borderRadius: "2px",
                              padding:      "1px 4px",
                            }}>
                              {h.priority}
                            </span>
                          )}
                          <span style={{
                            fontFamily: "var(--font-mono)",
                            fontSize:   "0.58rem",
                            color:      h.status === "done" ? "var(--accent-green)" : h.status === "cancelled" ? "var(--text-dim)" : "var(--accent-red)",
                          }}>
                            {relativeTime(h.timestamp)}
                          </span>
                        </div>
                      </div>
                    </button>
                    <button
                      onClick={(e) => removeHistory(e, i)}
                      style={{
                        position:   "absolute",
                        top:        "6px",
                        right:      "4px",
                        background: "none",
                        border:     "none",
                        color:      "var(--text-dim)",
                        cursor:     "pointer",
                        fontSize:   "12px",
                        lineHeight: 1,
                        padding:    "2px",
                      }}
                      onMouseEnter={(e) => { e.currentTarget.style.color = "var(--accent-red)"; }}
                      onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-dim)"; }}
                    >
                      ×
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
      </CollapsiblePane>

      {/* Right panel: stream + results */}
      <div style={{ flex: 1, overflowY: "auto", padding: "20px" }}>
        {!streaming && !streamDone && !jobId && (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", height: "100%", color: "var(--text-dim)" }}>
            <SearchIcon size={48} />
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", marginTop: "16px", letterSpacing: "0.06em" }}>
              Enter an address and run an investigation.
            </div>
            <div style={{ fontFamily: "var(--font-ui)", fontSize: "var(--text-xs)", color: "var(--text-dim)", marginTop: "6px" }}>
              Results stream live as the script runs.
            </div>
          </div>
        )}

        {/* Output header — shows the investigated address + label action */}
        {streamDone && address && (
          <div style={{
            display:        "flex",
            alignItems:     "center",
            justifyContent: "space-between",
            gap:            "12px",
            marginBottom:   "12px",
            paddingBottom:  "10px",
            borderBottom:   "1px solid var(--border-dim)",
          }}>
            <span style={{
              fontFamily:    "var(--font-mono)",
              fontSize:      "var(--text-xs)",
              color:         "var(--text-secondary)",
              letterSpacing: "0.04em",
              overflow:      "hidden",
              textOverflow:  "ellipsis",
              whiteSpace:    "nowrap",
            }}>
              <span style={{ color: "var(--text-dim)", letterSpacing: "0.1em" }}>TARGET&nbsp;</span>
              {address.trim()}
            </span>
            <LabelButton address={address.trim()} onLabelAddress={onLabelAddress} style={{ flexShrink: 0 }} />
          </div>
        )}

        {/* NEW: PhasePanes — console collapses to a strip once results land
            (its last line stays visible); it stays MOUNTED while collapsed so
            the SSE stream is never interrupted. */}
        {(streaming || streamDone) && jobId && (
          <CollapsiblePane
            title="CONSOLE"
            summary={lastLine}
            open={panes.console}
            onToggle={() => togglePane("console")}
            style={{ marginBottom: "16px" }}
          >
            <SSECapture
              url={`/api/investigate/stream/${jobId}`}
              active={streaming}
              onDone={handleDone}
              onLines={onLinesUpdate}
            />
          </CollapsiblePane>
        )}

        {streamDone && jobId && (
          <ScoreCard lines={lines} jobId={jobId} streamDone={streamDone} onPriority={handlePriority} address={address} chain={chain} />
        )}

        {/* NEW: InvestigateIntelPanel — embedded node intelligence, one
            surface instead of bouncing to the Trace tab to see entity intel.
            "Trace forward/backward/both" actually launch the job (see
            onTrace below), not just prefill the address. */}
        {streamDone && jobId && streamStatus !== "cancelled" && (
          <InvestigateIntelPanel
            jobId={jobId}
            streamDone={streamDone}
            address={address}
            chain={chain}
            onTraceLaunch={(addr, dir) => onTrace?.(addr, dir, chain)}
          />
        )}

        {streamDone && files.length > 0 && (
          <div style={{
            marginTop:    "16px",
            background:   "var(--bg-card)",
            border:       "1px solid var(--border-normal)",
            borderRadius: "2px",
            padding:      "14px",
          }}>
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", letterSpacing: "0.12em", color: "var(--text-secondary)", marginBottom: "10px" }}>
              OUTPUT FILES
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              {files.map((f) => (
                <div key={f.name} style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <a
                    href={`/api/files/${f.path}`}
                    download={f.name}
                    style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--accent-cyan)", textDecoration: "none" }}
                    onMouseEnter={(e) => { e.currentTarget.style.textDecoration = "underline"; }}
                    onMouseLeave={(e) => { e.currentTarget.style.textDecoration = "none"; }}
                  >
                    {f.name}
                  </a>
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>
                    {(f.size / 1024).toFixed(1)} KB
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ── SSECapture ────────────────────────────────────────────────────────

function SSECapture({ url, active, onDone, onLines }) {
  const [lines,   setLines]   = useState([]);
  const [done,    setDone]    = useState(false);
  const [status,  setStatus]  = useState(null);
  const [copied,  setCopied]  = useState(false);
  const bottomRef = useRef(null);

  async function handleCopy() {
    const text = lines.join("\n");
    try { await navigator.clipboard.writeText(text); }
    catch {
      const el = document.createElement("textarea");
      el.value = text; el.style.cssText = "position:fixed;opacity:0";
      document.body.appendChild(el); el.select(); document.execCommand("copy"); document.body.removeChild(el);
    }
    setCopied(true); setTimeout(() => setCopied(false), 2000);
  }

  useEffect(() => {
    if (!active || !url) return;
    setLines([]); setDone(false); setStatus(null);
    const es = new EventSource(url);
    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.line !== undefined) setLines((prev) => { const next = [...prev, msg.line]; onLines?.(next); return next; });
        if (msg.done) { setDone(true); setStatus(msg.status); onDone?.({ status: msg.status }); es.close(); }
      } catch {}
    };
    es.onerror = () => { setDone(true); setStatus("error"); onDone?.({ status: "error" }); es.close(); };
    return () => es.close();
  }, [url, active]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [lines]);

  const colorLine = (line) => {
    if (/error|exception|traceback/i.test(line))  return "var(--accent-red)";
    if (/warning/i.test(line))                    return "var(--score-medium)";
    if (/✅|completed/i.test(line))               return "var(--accent-green)";
    if (/🚨|CRITICAL/i.test(line))               return "var(--score-critical)";
    if (/🔴|HIGH/i.test(line))                   return "var(--score-high)";
    if (/═{3,}|─{3,}/.test(line))               return "var(--text-dim)";
    if (/INTELLIGENCE REPORT|BALANCE SHEET|RISK FLAGS|IDENTITY|COUNTERPARTIES|VOLUME/i.test(line)) return "var(--accent-cyan)";
    return "var(--text-secondary)";
  };

  const headerStatus = () => {
    if (!done) return (
      <span style={{ display: "flex", alignItems: "center", gap: "6px", color: "var(--text-secondary)" }}>
        <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent-green)", animation: "dot-blink 0.8s ease-in-out infinite" }} />
        Running…
      </span>
    );
    if (status === "cancelled") return <span style={{ color: "var(--text-secondary)" }}>Cancelled</span>;
    if (status === "done")      return <span style={{ color: "var(--accent-green)" }}>Completed</span>;
    return <span style={{ color: "var(--accent-red)" }}>Error</span>;
  };

  return (
    <div style={{ background: "#060a14", border: "1px solid var(--border-normal)", borderRadius: "2px", overflow: "hidden", marginBottom: "16px" }}>
      {/* Terminal chrome */}
      <div style={{
        display:        "flex",
        alignItems:     "center",
        justifyContent: "space-between",
        padding:        "6px 12px",
        background:     "var(--bg-elevated)",
        borderBottom:   "1px solid var(--border-dim)",
      }}>
        <div style={{ display: "flex", gap: "6px" }}>
          <span style={{ width: "10px", height: "10px", borderRadius: "50%", background: "rgba(239,68,68,0.5)" }} />
          <span style={{ width: "10px", height: "10px", borderRadius: "50%", background: "rgba(234,179,8,0.5)" }} />
          <span style={{ width: "10px", height: "10px", borderRadius: "50%", background: "rgba(34,197,94,0.5)" }} />
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.65rem" }}>{headerStatus()}</div>
          {lines.length > 0 && (
            <button
              onClick={handleCopy}
              style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "0.60rem",
                letterSpacing: "0.08em",
                padding:      "1px 8px",
                border:       `1px solid ${copied ? "var(--accent-green)" : "var(--border-normal)"}`,
                borderRadius: "2px",
                background:   copied ? "rgba(16,185,129,0.1)" : "transparent",
                color:        copied ? "var(--accent-green)" : "var(--text-secondary)",
                cursor:       "pointer",
                transition:   "all 0.15s",
              }}
            >
              {copied ? "COPIED" : "COPY"}
            </button>
          )}
        </div>
      </div>

      {/* Terminal body */}
      <div style={{ height: "400px", overflowY: "auto", padding: "12px 14px", fontFamily: "var(--font-mono)", fontSize: "0.75rem" }}>
        {lines.length === 0 && (
          <div style={{ color: "var(--text-dim)", animation: "dot-blink 1s ease-in-out infinite" }}>Waiting for output…</div>
        )}
        {lines.map((l, i) => (
          <div key={i} className="terminal-line" style={{ color: colorLine(l) }}>{l || " "}</div>
        ))}
        <div ref={bottomRef} />
      </div>

      {/* Footer */}
      <div style={{
        display:        "flex",
        justifyContent: "space-between",
        padding:        "4px 12px",
        background:     "var(--bg-elevated)",
        borderTop:      "1px solid var(--border-dim)",
        fontFamily:     "var(--font-mono)",
        fontSize:       "0.60rem",
        color:          "var(--text-secondary)",
      }}>
        <span>{lines.length} lines</span>
        {done && (
          status === "done"
            ? <span style={{ color: "var(--accent-green)" }}>Exit 0</span>
            : status === "cancelled"
              ? <span>Cancelled</span>
              : <span style={{ color: "var(--accent-red)" }}>Non-zero exit</span>
        )}
      </div>
    </div>
  );
}
