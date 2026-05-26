import { useState, useEffect, useRef } from "react";
import TraceGraph from "./TraceGraph.jsx";
import CopyAddress from "./CopyAddress.jsx";
import { NetworkIcon, ChevronDownIcon, ChevronUpIcon } from "./Icons.jsx";

const CHAINS = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];
const DEPTHS = [1, 2, 3];

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test(addr.trim());
}

function colorLine(line) {
  if (/error|exception|traceback|fail/i.test(line)) return "text-red-400";
  if (/warning|warn/i.test(line)) return "text-yellow-400";
  if (/✅|success|complete|done/i.test(line)) return "text-green-400";
  if (/🚨|critical|high.severity/i.test(line)) return "text-red-500";
  if (/🔴|high/i.test(line)) return "text-orange-400";
  if (/═{3,}|─{3,}/.test(line)) return "text-slate-500";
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

// job prop = { jobId, address, chain, direction, depth, minEth } | null — lifted from App.jsx.
// Lazy initialisers read it once on mount; subsequent prop changes are ignored by useState.
export default function TraceTab({ job, onJobStart, prefillAddress, onConsumed, onInvestigate }) {
  const [address, setAddress] = useState(() => job?.address ?? "");
  const [chain, setChain] = useState(() => job?.chain ?? "ethereum");
  const [direction, setDirection] = useState(() => job?.direction ?? "forward");
  const [depth, setDepth] = useState(() => job?.depth ?? 2);
  const [minEth, setMinEth] = useState(() => job?.minEth ?? "0.1");

  const [jobId, setJobId] = useState(() => job?.jobId ?? null);
  const [streaming, setStreaming] = useState(() => !!job?.jobId);
  const [streamDone, setStreamDone] = useState(false);
  const [streamStatus, setStreamStatus] = useState(null);
  const [error, setError] = useState(null);

  const [edges, setEdges] = useState([]);
  const [traceNodes, setTraceNodes] = useState([]);
  const [edgesLoading, setEdgesLoading] = useState(false);
  const [logLines, setLogLines] = useState([]);
  const [view, setView] = useState("graph"); // "graph" | "logs"
  const [restoredFrom, setRestoredFrom] = useState(null); // { address, completedAt } or null

  // NEW: Restore trace from localStorage on mount
  useEffect(() => {
    const saved = localStorage.getItem('blockchain_last_trace');
    if (saved) {
      try {
        const state = JSON.parse(saved);
        setAddress(state.address);
        setDirection(state.direction);
        setDepth(state.depth);
        setMinEth(state.minEth);
        setChain(state.chain);
        setEdges(state.edges || []);
        setTraceNodes(state.nodes || []);
        setLogLines(state.lines || []);
        setStreamDone(true);
        setView("graph");
        setRestoredFrom({ address: state.address, completedAt: state.completedAt });
      } catch (e) {
        console.error("[TraceTab] Failed to restore trace from localStorage:", e);
        localStorage.removeItem('blockchain_last_trace');
      }
    }
  }, []);

  useEffect(() => {
    if (prefillAddress) {
      setAddress(prefillAddress);
      onConsumed?.();
    }
  }, [prefillAddress]);

  async function handleRun() {
    const addr = address.trim();
    if (!addr) { setError("Enter an address."); return; }
    if (!isValidAddress(addr)) { setError("Invalid Ethereum address."); return; }

    // NEW: Clear localStorage when starting a new trace
    localStorage.removeItem('blockchain_last_trace');
    setRestoredFrom(null);

    setError(null);
    setJobId(null);
    setStreaming(false);
    setStreamDone(false);
    setEdges([]);
    setTraceNodes([]);
    setLogLines([]);
    setView("graph");
    onJobStart?.(null);

    try {
      const res = await fetch("/api/trace", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ address: addr, direction, depth, min_eth: parseFloat(minEth) || 0.1, chain }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.error || "Server error"); return; }
      onJobStart?.({ jobId: data.job_id, address: addr, chain, direction, depth, minEth });
      setJobId(data.job_id);
      setStreaming(true);
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleCancel() {
    if (!jobId) return;
    try {
      await fetch(`/api/trace/cancel/${jobId}`, { method: "POST" });
    } catch {}
    // TraceTerminal SSE will fire done+cancelled — UI updates via handleDone
  }

  function handleDone({ status }) {
    setStreamDone(true);
    setStreamStatus(status);
    setStreaming(false);
    if (jobId) {
      setEdgesLoading(true);
      // FIX 2: Retry with exponential backoff in case CSV is still being written
      // Add explicit error handling and logging
      const fetchWithRetry = async (maxRetries = 5) => {
        for (let attempt = 0; attempt < maxRetries; attempt++) {
          try {
            const r = await fetch(`/api/trace/result/${jobId}`);
            if (!r.ok) {
              console.error(`[Trace] Graph data fetch failed: ${r.status} ${r.statusText} on attempt ${attempt + 1}`);
              if (attempt < maxRetries - 1) {
                await new Promise(resolve => setTimeout(resolve, 100 * Math.pow(2, attempt)));
              }
              continue;
            }
            const d = await r.json();
            console.log(`[Trace] Graph data received on attempt ${attempt + 1}:`, d.edges?.length, 'edges,', d.nodes?.length, 'nodes');

            // Only accept result if it has edges; retry if empty
            if (d.edges && d.edges.length > 0) {
              setEdges(d.edges);
              const nodesWithoutPositions = d.nodes || [];
              setTraceNodes(nodesWithoutPositions);
              setEdgesLoading(false);
              // NEW: Save trace state to localStorage for persistence across refreshes
              const traceState = {
                address: address.trim(),
                direction,
                depth,
                minEth: parseFloat(minEth) || 0.1,
                chain,
                edges: d.edges,
                nodes: nodesWithoutPositions.map(n => ({ ...n, x: undefined, y: undefined })),
                lines: logLines,
                completedAt: new Date().toISOString(),
              };
              localStorage.setItem('blockchain_last_trace', JSON.stringify(traceState));
              return;
            } else {
              console.warn(`[Trace] No edges returned — graph will be empty on attempt ${attempt + 1}`);
              if (attempt < maxRetries - 1) {
                await new Promise(resolve => setTimeout(resolve, 100 * Math.pow(2, attempt)));
              }
            }
          } catch (err) {
            console.error(`[Trace] Graph data fetch error on attempt ${attempt + 1}:`, err);
            if (attempt < maxRetries - 1) {
              await new Promise(resolve => setTimeout(resolve, 100 * Math.pow(2, attempt)));
            }
          }
        }
        // After all retries, set whatever we have
        console.warn('[Trace] All retries exhausted, setting empty graph state');
        setEdgesLoading(false);
      };
      fetchWithRetry();
    }
  }

  useEffect(() => {
    if (streamDone && jobId && edges.length === 0) {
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

  return (
    <div className="h-full flex overflow-hidden">
      {/* Controls */}
      <div className="w-64 shrink-0 bg-navy-800 border-r border-navy-600 p-4 flex flex-col gap-4 overflow-y-auto">
        <h2 className="text-xs font-bold text-slate-400 uppercase tracking-wider">Fund Tracer</h2>

        <div>
          <label className="block text-xs text-slate-500 mb-1">Target address</label>
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && canRun && handleRun()}
            placeholder="0x…"
            className="w-full bg-navy-700 border border-navy-600 text-slate-200 text-xs rounded px-3 py-2 font-mono placeholder-slate-600 focus:outline-none focus:border-cyan-700"
          />
        </div>

        <div>
          <label className="block text-xs text-slate-500 mb-1.5">Direction</label>
          <div className="flex rounded overflow-hidden border border-navy-600">
            {["forward", "backward"].map((d) => (
              <button
                key={d}
                onClick={() => setDirection(d)}
                className={`flex-1 py-1.5 text-xs font-mono transition-colors ${
                  direction === d
                    ? "bg-cyan-800 text-cyan-100"
                    : "bg-navy-700 text-slate-400 hover:bg-navy-600"
                }`}
              >
                {d === "forward" ? "→ Forward" : "← Backward"}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-xs text-slate-500 mb-1.5">Depth</label>
          <div className="flex gap-1">
            {DEPTHS.map((d) => (
              <button
                key={d}
                onClick={() => setDepth(d)}
                className={`flex-1 py-1.5 text-xs font-mono rounded transition-colors ${
                  depth === d
                    ? "bg-cyan-800 text-cyan-100"
                    : "bg-navy-700 text-slate-400 hover:bg-navy-600"
                }`}
              >
                {d}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-xs text-slate-500 mb-1">Min ETH</label>
          <input
            type="number"
            value={minEth}
            onChange={(e) => setMinEth(e.target.value)}
            step="0.01"
            min="0"
            className="w-full bg-navy-700 border border-navy-600 text-slate-200 text-xs rounded px-3 py-2 font-mono"
          />
        </div>

        <div>
          <label className="block text-xs text-slate-500 mb-1">Chain</label>
          <select
            value={chain}
            onChange={(e) => setChain(e.target.value)}
            className="w-full bg-navy-700 border border-navy-600 text-slate-200 text-xs rounded px-2 py-2 font-mono"
          >
            {CHAINS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>

        <button
          onClick={handleRun}
          disabled={!canRun}
          className={`w-full py-2 rounded text-sm font-bold transition-colors ${
            canRun
              ? "bg-cyan-700 hover:bg-cyan-600 text-white"
              : "bg-navy-600 text-slate-500 cursor-not-allowed"
          }`}
        >
          {streaming ? "Tracing…" : "Run Trace"}
        </button>

        {/* Cancel button — shown only while streaming */}
        {streaming && jobId && (
          <button
            onClick={handleCancel}
            className="w-full py-1.5 rounded text-xs font-bold bg-red-900/60 hover:bg-red-800 text-red-300 border border-red-700 transition-colors"
          >
            ✕ Cancel
          </button>
        )}

        {streamDone && streamStatus === "cancelled" && (
          <div className="text-xs text-amber-400 bg-amber-950/30 border border-amber-800 rounded px-2 py-1.5">
            Trace cancelled — re-run with the button above
          </div>
        )}

        {error && (
          <div className="text-xs text-red-400 bg-red-950/30 border border-red-800 rounded px-2 py-1.5">
            {error}
          </div>
        )}

        {edges.length > 0 && (
          <div className="bg-navy-700 rounded-lg p-3 text-xs space-y-1">
            <div className="text-slate-400 font-bold uppercase tracking-wider mb-2">Graph Stats</div>
            <div className="flex justify-between">
              <span className="text-slate-500">Edges</span>
              <span className="text-slate-200 font-mono">{edges.length}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Unique nodes</span>
              <span className="text-slate-200 font-mono">
                {new Set(edges.flatMap((e) => [e.from, e.to])).size}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Total ETH</span>
              <span className="text-slate-200 font-mono">
                {edges.reduce((s, e) => s + (parseFloat(e.weight) || 0), 0).toFixed(4)}
              </span>
            </div>
          </div>
        )}

        {/* NEW: Restore indicator */}
        {restoredFrom && (
          <div className="bg-slate-950/50 border border-slate-700 rounded px-2 py-1.5 text-xs text-slate-500 flex flex-col gap-1">
            <div className="text-slate-400">
              ↻ Restored from previous session
              {restoredFrom.completedAt && (
                <span className="text-slate-600 block text-xs mt-0.5">
                  {new Date(restoredFrom.completedAt).toLocaleString()}
                </span>
              )}
            </div>
            <button
              onClick={() => {
                localStorage.removeItem('blockchain_last_trace');
                setRestoredFrom(null);
                setEdges([]);
                setTraceNodes([]);
                setLogLines([]);
                setStreamDone(false);
                handleRun();
              }}
              className="text-xs text-slate-400 hover:text-slate-200 transition-colors text-left"
            >
              Run new trace to replace
            </button>
          </div>
        )}
      </div>

      {/* Main content */}
      <div className="flex-1 overflow-y-auto p-6 space-y-4">
        {!streaming && !streamDone && !jobId && (
          <div className="flex flex-col items-center justify-center h-full text-slate-600">
            <div className="w-16 h-16 mb-4 text-slate-500"><NetworkIcon size={64} /></div>
            <div className="text-sm">Configure parameters and run a trace.</div>
          </div>
        )}

        {/* Live terminal — visible only while the trace is running */}
        {streaming && jobId && (
          <TraceTerminal
            url={`/api/trace/stream/${jobId}`}
            active={streaming}
            onDone={handleDone}
            onLines={setLogLines}
          />
        )}

        {/* Toggle — right-aligned, appears only after trace completes with results */}
        {showToggle && (
          <div className="flex justify-end">
            <div className="inline-flex rounded overflow-hidden border border-navy-600">
              <button
                onClick={() => setView("graph")}
                className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-mono border-r border-navy-600 transition-colors ${
                  view === "graph"
                    ? "bg-navy-700 text-slate-100"
                    : "bg-transparent text-slate-400 hover:bg-navy-800 hover:text-slate-200"
                }`}
              >
                <GraphIcon />
                Graph
              </button>
              <button
                onClick={() => setView("logs")}
                className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-mono transition-colors ${
                  view === "logs"
                    ? "bg-navy-700 text-slate-100"
                    : "bg-transparent text-slate-400 hover:bg-navy-800 hover:text-slate-200"
                }`}
              >
                <TerminalIcon />
                Raw Logs
              </button>
            </div>
          </div>
        )}

        {/* Graph or raw logs — switches on toggle; only shown after streaming ends */}
        {(streamDone || edges.length > 0) && (
          view === "logs" && showToggle
            ? <LogPanel lines={logLines} />
            : edgesLoading
              ? <div className="text-slate-500 text-sm animate-pulse">Loading graph data…</div>
              : <TraceGraph
                  edges={edges}
                  nodes={traceNodes}
                  seedAddress={address.trim()}
                  direction={direction}
                  onNodeClick={(addr) => onInvestigate?.(addr)}
                />
        )}

        {/* Edge table — permanently visible below both toggle states */}
        {edges.length > 0 && (
          <EdgeTable edges={edges} onInvestigate={onInvestigate} />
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
          <div className="flex items-center gap-2 text-xs text-slate-500">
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
          <div className="text-slate-600 animate-pulse">Waiting for output…</div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={`terminal-line ${colorLine(line)}`}>{line || " "}</div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="px-4 py-1.5 bg-navy-800 border-t border-navy-600 text-xs text-slate-600 flex justify-between">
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
          <div className="text-xs text-slate-500">Trace log</div>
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
          <div className="text-slate-600">No log output captured.</div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={`terminal-line ${colorLine(line)}`}>{line || " "}</div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="px-4 py-1.5 bg-navy-800 border-t border-navy-600 text-xs text-slate-600">
        <span>{lines.length} lines</span>
      </div>
    </div>
  );
}

// ── EdgeTable ─────────────────────────────────────────────────────────────────
function EdgeTable({ edges, onInvestigate }) {
  const [sortKey, setSortKey] = useState("weight");
  const [sortDir, setSortDir] = useState(-1);

  const sorted = [...edges].sort((a, b) => {
    const av = parseFloat(a[sortKey]) || 0;
    const bv = parseFloat(b[sortKey]) || 0;
    return sortDir * (bv - av);
  });

  function toggleSort(key) {
    if (sortKey === key) setSortDir((d) => -d);
    else { setSortKey(key); setSortDir(-1); }
  }

  const Th = ({ col, label }) => (
    <th
      onClick={() => toggleSort(col)}
      className="px-3 py-2 text-left text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer hover:text-slate-200 select-none flex items-center gap-1"
    >
      {label}
      {sortKey === col ? (
        sortDir === -1 ? <ChevronDownIcon size={14} className="inline text-cyan-400" /> : <ChevronUpIcon size={14} className="inline text-cyan-400" />
      ) : (
        <ChevronUpIcon size={14} className="inline text-slate-700" />
      )}
    </th>
  );

  return (
    <div className="bg-navy-800 border border-navy-600 rounded-lg overflow-hidden">
      <div className="px-4 py-3 border-b border-navy-600 text-xs font-bold text-slate-400 uppercase tracking-wider">
        Edge List ({edges.length} hops)
      </div>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="bg-navy-900">
            <tr>
              <Th col="from" label="From" />
              <Th col="to" label="To" />
              <Th col="weight" label="ETH" />
            </tr>
          </thead>
          <tbody>
            {sorted.map((edge, i) => (
              <tr key={i} className="border-t border-navy-700 hover:bg-navy-700/40">
                <td className="px-3 py-2">
                  <CopyAddress address={edge.from}>
                    <button
                      onClick={() => onInvestigate?.(edge.from)}
                      className="font-mono text-xs text-slate-300 hover:text-cyan-400 hover:underline"
                      title={edge.from}
                    >
                      {edge.from?.slice(0, 10)}…{edge.from?.slice(-4)}
                    </button>
                  </CopyAddress>
                </td>
                <td className="px-3 py-2">
                  <CopyAddress address={edge.to}>
                    <button
                      onClick={() => onInvestigate?.(edge.to)}
                      className="font-mono text-xs text-slate-300 hover:text-cyan-400 hover:underline"
                      title={edge.to}
                    >
                      {edge.to?.slice(0, 10)}…{edge.to?.slice(-4)}
                    </button>
                  </CopyAddress>
                </td>
                <td className="px-3 py-2 font-mono text-xs text-cyan-400">
                  {parseFloat(edge.weight).toFixed(5)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
