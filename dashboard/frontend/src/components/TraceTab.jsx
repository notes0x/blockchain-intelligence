import { useState, useEffect, useRef } from "react";
import LiveStream from "./LiveStream.jsx";
import TraceGraph from "./TraceGraph.jsx";

const CHAINS = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];
const DEPTHS = [1, 2, 3];

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test(addr.trim());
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
  // If there is an existing job, start in streaming mode so LiveStream reconnects immediately.
  const [streaming, setStreaming] = useState(() => !!job?.jobId);
  const [streamDone, setStreamDone] = useState(false);
  const [error, setError] = useState(null);

  const [edges, setEdges] = useState([]);
  const [edgesLoading, setEdgesLoading] = useState(false);

  // Consume prefilled address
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

    setError(null);
    setJobId(null);
    setStreaming(false);
    setStreamDone(false);
    setEdges([]);
    onJobStart?.(null); // clear previous lifted job before the new one is known

    try {
      const res = await fetch("/api/trace", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ address: addr, direction, depth, min_eth: parseFloat(minEth) || 0.1, chain }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.error || "Server error"); return; }
      onJobStart?.({ jobId: data.job_id, address: addr, chain, direction, depth, minEth }); // persist to App
      setJobId(data.job_id);
      setStreaming(true);
    } catch (e) {
      setError(e.message);
    }
  }

  function handleDone({ status }) {
    setStreamDone(true);
    setStreaming(false);
    // Fetch graph edges after completion
    if (jobId) {
      setEdgesLoading(true);
      fetch(`/api/trace/result/${jobId}`)
        .then((r) => r.json())
        .then((d) => {
          setEdges(d.edges || []);
          setEdgesLoading(false);
        })
        .catch(() => setEdgesLoading(false));
    }
  }

  // Fetch results when jobId becomes available and stream is done
  useEffect(() => {
    if (streamDone && jobId && edges.length === 0) {
      setEdgesLoading(true);
      fetch(`/api/trace/result/${jobId}`)
        .then((r) => r.json())
        .then((d) => { setEdges(d.edges || []); setEdgesLoading(false); })
        .catch(() => setEdgesLoading(false));
    }
  }, [streamDone, jobId]);

  const canRun = !streaming;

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

        {error && (
          <div className="text-xs text-red-400 bg-red-950/30 border border-red-800 rounded px-2 py-1.5">
            {error}
          </div>
        )}

        {/* Summary */}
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
      </div>

      {/* Main content */}
      <div className="flex-1 overflow-y-auto p-6 space-y-4">
        {!streaming && !streamDone && !jobId && (
          <div className="flex flex-col items-center justify-center h-full text-slate-600">
            <div className="text-5xl mb-4">🕸</div>
            <div className="text-sm">Configure parameters and run a trace.</div>
          </div>
        )}

        {/* Live stream */}
        {(streaming || streamDone) && jobId && (
          <LiveStream
            url={`/api/trace/stream/${jobId}`}
            active={streaming}
            onDone={handleDone}
          />
        )}

        {/* Graph */}
        {(streamDone || edges.length > 0) && (
          edgesLoading
            ? <div className="text-slate-500 text-sm animate-pulse">Loading graph data…</div>
            : <TraceGraph
                edges={edges}
                seedAddress={address.trim()}
                onNodeClick={(addr) => onInvestigate?.(addr)}
              />
        )}

        {/* Edge table */}
        {edges.length > 0 && (
          <EdgeTable edges={edges} onInvestigate={onInvestigate} />
        )}
      </div>
    </div>
  );
}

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
      className="px-3 py-2 text-left text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer hover:text-slate-200 select-none"
    >
      {label} {sortKey === col ? (sortDir === -1 ? "↓" : "↑") : <span className="text-slate-700">↕</span>}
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
                  <button
                    onClick={() => onInvestigate?.(edge.from)}
                    className="font-mono text-xs text-slate-300 hover:text-cyan-400 hover:underline"
                    title={edge.from}
                  >
                    {edge.from?.slice(0, 10)}…{edge.from?.slice(-4)}
                  </button>
                </td>
                <td className="px-3 py-2">
                  <button
                    onClick={() => onInvestigate?.(edge.to)}
                    className="font-mono text-xs text-slate-300 hover:text-cyan-400 hover:underline"
                    title={edge.to}
                  >
                    {edge.to?.slice(0, 10)}…{edge.to?.slice(-4)}
                  </button>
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
