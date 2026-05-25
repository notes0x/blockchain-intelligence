import { useState, useEffect, useRef } from "react";
import LiveStream from "./LiveStream.jsx";
import ScoreCard from "./ScoreCard.jsx";
import { SearchIcon } from "./Icons.jsx";

const CHAINS = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];

const PRIORITY_BADGE = {
  CRITICAL: "bg-red-700 text-red-100",
  HIGH:     "bg-orange-700 text-orange-100",
  ELEVATED: "bg-amber-700 text-amber-100",
  REVIEW:   "bg-yellow-700 text-yellow-100",
  LOW:      "bg-green-800 text-green-100",
};

const HISTORY_KEY = "inv_history";

function loadHistory() {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function saveHistory(entries) {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(entries));
  } catch {}
}

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test(addr.trim());
}

function relativeTime(ts) {
  if (!ts) return "—";
  const diff = Date.now() - ts;
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return new Date(ts).toLocaleDateString();
}

// job prop = { jobId, address, chain } | null — lifted from App.jsx so it survives tab switches.
// Lazy initialisers read it once on mount; subsequent prop changes are ignored by useState.
export default function InvestigateTab({ job, onJobStart, prefillAddress, onConsumed, onTrace }) {
  const [address, setAddress] = useState(() => job?.address ?? "");
  const [chain, setChain] = useState(() => job?.chain ?? "ethereum");
  const [jobId, setJobId] = useState(() => job?.jobId ?? null);
  // If there is an existing job, start in streaming mode so SSECapture reconnects immediately.
  const [streaming, setStreaming] = useState(() => !!job?.jobId);
  const [streamDone, setStreamDone] = useState(false);
  const [streamStatus, setStreamStatus] = useState(null);
  const [lines, setLines] = useState([]);
  const [error, setError] = useState(null);
  const [files, setFiles] = useState([]);

  // Persistent history via localStorage
  const [history, setHistory] = useState(() => loadHistory());

  // Save history on every change
  useEffect(() => {
    saveHistory(history);
  }, [history]);

  // Consume prefilled address from other tabs
  useEffect(() => {
    if (prefillAddress) {
      setAddress(prefillAddress);
      onConsumed?.();
    }
  }, [prefillAddress]);

  const streamUrl = jobId ? `/api/investigate/stream/${jobId}` : null;

  async function handleRun() {
    const addr = address.trim();
    if (!addr) { setError("Enter an address."); return; }
    if (!isValidAddress(addr)) { setError("Invalid Ethereum address (must be 0x + 40 hex chars)."); return; }

    setError(null);
    setJobId(null);
    setStreaming(false);
    setStreamDone(false);
    setStreamStatus(null);
    setLines([]);
    setFiles([]);
    onJobStart?.(null); // clear any previous lifted job before the new one is known

    try {
      const res = await fetch("/api/investigate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ address: addr, chain }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.error || "Server error"); return; }
      onJobStart?.({ jobId: data.job_id, address: addr, chain }); // persist to App
      setJobId(data.job_id);
      setStreaming(true);
      // Add to history immediately
      setHistory((prev) => {
        const entry = {
          address: addr,
          chain,
          timestamp: Date.now(),
          priority: null,
          jobId: data.job_id,
          status: "running",
        };
        return [entry, ...prev.filter((h) => h.jobId !== data.job_id).slice(0, 9)];
      });
    } catch (e) {
      setError(e.message);
    }
  }

  async function handleCancel() {
    if (!jobId) return;
    try {
      await fetch(`/api/investigate/cancel/${jobId}`, { method: "POST" });
    } catch {}
    // SSE will send done+cancelled — UI updates via handleDone
  }

  function handleDone({ status }) {
    setStreamDone(true);
    setStreamStatus(status);
    setStreaming(false);
    // Fetch output files
    if (jobId) {
      fetch(`/api/investigate/files/${jobId}`)
        .then((r) => r.json())
        .then((d) => setFiles(d.files || []))
        .catch(() => {});
    }
    // Update history entry status
    setHistory((prev) =>
      prev.map((h) => (h.jobId === jobId ? { ...h, status } : h))
    );
  }

  function handlePriority(priority) {
    if (!jobId) return;
    setHistory((prev) =>
      prev.map((h) => (h.jobId === jobId ? { ...h, priority } : h))
    );
  }

  function removeHistoryEntry(e, idx) {
    e.stopPropagation();
    setHistory((prev) => prev.filter((_, i) => i !== idx));
  }

  const canRun = !streaming;

  return (
    <div className="h-full flex overflow-hidden">
      {/* Left panel: controls + history */}
      <div className="w-72 shrink-0 bg-navy-800 border-r border-navy-600 flex flex-col">
        <div className="p-4 border-b border-navy-600">
          <h2 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-4">Investigate</h2>

          <label className="block text-xs text-slate-500 mb-1">Target address</label>
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && canRun && handleRun()}
            placeholder="0x…"
            className="w-full bg-navy-700 border border-navy-600 text-slate-200 text-xs rounded px-3 py-2 font-mono mb-3 placeholder-slate-600 focus:outline-none focus:border-cyan-700"
          />

          <label className="block text-xs text-slate-500 mb-1">Chain</label>
          <select
            value={chain}
            onChange={(e) => setChain(e.target.value)}
            className="w-full bg-navy-700 border border-navy-600 text-slate-200 text-xs rounded px-2 py-2 font-mono mb-4"
          >
            {CHAINS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>

          <button
            onClick={handleRun}
            disabled={!canRun}
            className={`w-full py-2 rounded text-sm font-bold transition-colors ${
              canRun
                ? "bg-cyan-700 hover:bg-cyan-600 text-white"
                : "bg-navy-600 text-slate-500 cursor-not-allowed"
            }`}
          >
            {streaming ? "Running…" : "Run Investigation"}
          </button>

          {/* Cancel button — shown only while streaming */}
          {streaming && jobId && (
            <button
              onClick={handleCancel}
              className="mt-2 w-full py-1.5 rounded text-xs font-bold bg-red-900/60 hover:bg-red-800 text-red-300 border border-red-700 transition-colors"
            >
              ✕ Cancel
            </button>
          )}

          {error && (
            <div className="mt-3 text-xs text-red-400 bg-red-950/30 border border-red-800 rounded px-2 py-1.5">
              {error}
            </div>
          )}

          {streamDone && streamStatus === "cancelled" && (
            <div className="mt-3 text-xs text-slate-400 bg-navy-700/50 border border-navy-600 rounded px-2 py-1.5">
              Cancelled — re-run with the button above
            </div>
          )}

          {streamDone && address && streamStatus !== "cancelled" && (
            <button
              onClick={() => onTrace?.(address.trim())}
              className="mt-3 w-full py-1.5 rounded text-xs text-slate-300 bg-navy-700 hover:bg-navy-600 border border-navy-500 transition-colors"
            >
              Trace this address →
            </button>
          )}
        </div>

        {/* History */}
        {history.length > 0 && (
          <div className="flex-1 overflow-y-auto p-4">
            <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider mb-3">History</h3>
            <div className="space-y-2">
              {history.map((h, i) => (
                <div key={i} className="relative group">
                  <button
                    onClick={() => { setAddress(h.address); setChain(h.chain); }}
                    className="w-full text-left px-2 py-2 pr-6 rounded bg-navy-700/50 hover:bg-navy-700 text-xs"
                  >
                    <div className="font-mono text-slate-300 truncate">{h.address.slice(0, 18)}…</div>
                    <div className="text-slate-500 flex justify-between mt-0.5 items-center gap-1">
                      <span>{h.chain}</span>
                      <div className="flex items-center gap-1.5">
                        {h.priority ? (
                          <span className={`text-xs px-1.5 py-0.5 rounded font-bold font-mono ${PRIORITY_BADGE[h.priority] || "bg-slate-600 text-slate-200"}`}>
                            {h.priority}
                          </span>
                        ) : (
                          <span className="text-slate-600">—</span>
                        )}
                        <span className={h.status === "done" ? "text-green-500" : h.status === "cancelled" ? "text-slate-500" : "text-red-500"}>
                          {relativeTime(h.timestamp)}
                        </span>
                      </div>
                    </div>
                  </button>
                  <button
                    onClick={(e) => removeHistoryEntry(e, i)}
                    className="absolute top-1.5 right-1.5 text-slate-600 hover:text-slate-300 text-xs leading-none px-1 hidden group-hover:block"
                    title="Remove"
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Right panel: stream + results */}
      <div className="flex-1 overflow-y-auto p-6">
        {!streaming && !streamDone && !jobId && (
          <div className="flex flex-col items-center justify-center h-full text-slate-600">
            <div className="w-16 h-16 mb-4 text-slate-500"><SearchIcon size={64} /></div>
            <div className="text-sm">Enter an address and run an investigation.</div>
            <div className="text-xs mt-2">Results stream live as the script runs.</div>
          </div>
        )}

        {/* SSE terminal — captures lines for ScoreCard */}
        {(streaming || streamDone) && jobId && (
          <SSECapture
            url={`/api/investigate/stream/${jobId}`}
            active={streaming}
            onDone={handleDone}
            onLines={setLines}
          />
        )}

        {/* Structured cards after completion */}
        {streamDone && lines.length > 0 && (
          <ScoreCard lines={lines} jobId={jobId} onPriority={handlePriority} />
        )}

        {/* Output files */}
        {streamDone && files.length > 0 && (
          <div className="mt-4 bg-navy-800 border border-navy-600 rounded-lg p-4">
            <h3 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-3">Output Files</h3>
            <div className="space-y-1.5">
              {files.map((f) => (
                <div key={f.name} className="flex items-center justify-between text-xs">
                  <a
                    href={`/api/files/${f.path}`}
                    download={f.name}
                    className="font-mono text-cyan-400 hover:text-cyan-300 hover:underline"
                  >
                    {f.name}
                  </a>
                  <span className="text-slate-500">{(f.size / 1024).toFixed(1)} KB</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * SSECapture — manages one SSE connection, renders the terminal view,
 * and forwards lines to the parent for structured parsing.
 * Does NOT use LiveStream (to avoid a second connection).
 */
function SSECapture({ url, active, onDone, onLines }) {
  const [lines, setLines] = useState([]);
  const [done, setDone] = useState(false);
  const [status, setStatus] = useState(null);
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
    if (!active || !url) return;
    setLines([]);
    setDone(false);
    setStatus(null);

    const es = new EventSource(url);

    es.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.line !== undefined) {
          setLines((prev) => {
            const next = [...prev, msg.line];
            onLines?.(next);
            return next;
          });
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

  const colorLine = (line) => {
    if (/error|exception|traceback/i.test(line)) return "text-red-400";
    if (/warning/i.test(line)) return "text-yellow-400";
    if (/✅|completed/i.test(line)) return "text-green-400";
    if (/🚨|CRITICAL/i.test(line)) return "text-red-500";
    if (/🔴|HIGH/i.test(line)) return "text-orange-400";
    if (/═{3,}|─{3,}/.test(line)) return "text-slate-500";
    if (/INTELLIGENCE REPORT|BALANCE SHEET|RISK FLAGS|IDENTITY|COUNTERPARTIES|VOLUME/i.test(line))
      return "text-cyan-400 font-bold";
    return "text-slate-300";
  };

  function headerStatus() {
    if (!done) return (
      <>
        <span className="w-2 h-2 rounded-full bg-green-400 animate-pulse" />
        Running…
      </>
    );
    if (status === "cancelled") return <span className="text-slate-400">Cancelled</span>;
    if (status === "done")      return <span className="text-green-400">Completed</span>;
    return <span className="text-red-400">Error</span>;
  }

  function footerStatus() {
    if (!done) return null;
    if (status === "cancelled") return <span className="text-slate-400">Cancelled</span>;
    if (status === "done")      return <span className="text-green-500">Exit 0</span>;
    return <span className="text-red-500">Non-zero exit</span>;
  }

  return (
    <div className="bg-navy-950 border border-navy-600 rounded-lg overflow-hidden mb-4">
      <div className="flex items-center justify-between px-4 py-2 bg-navy-800 border-b border-navy-600">
        <div className="flex gap-1.5">
          <span className="w-3 h-3 rounded-full bg-red-500/60" />
          <span className="w-3 h-3 rounded-full bg-yellow-500/60" />
          <span className="w-3 h-3 rounded-full bg-green-500/60" />
        </div>
        <div className="flex items-center gap-2">
          <div className="text-xs text-slate-500 flex items-center gap-2">
            {headerStatus()}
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
      <div className="overflow-y-auto p-4 font-mono text-xs space-y-0.5" style={{ height: 400, background: "#060a14" }}>
        {lines.length === 0 && <div className="text-slate-600 animate-pulse">Waiting for output…</div>}
        {lines.map((l, i) => (
          <div key={i} className={`terminal-line ${colorLine(l)}`}>{l || " "}</div>
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="px-4 py-1.5 bg-navy-800 border-t border-navy-600 text-xs text-slate-600 flex justify-between">
        <span>{lines.length} lines</span>
        {footerStatus()}
      </div>
    </div>
  );
}
