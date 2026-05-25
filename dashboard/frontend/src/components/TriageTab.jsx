import { useState, useEffect } from "react";
import CopyAddress from "./CopyAddress.jsx";
import { ChecklistIcon, ChevronDownIcon, ChevronUpIcon, LinkIcon } from "./Icons.jsx";

const PRIORITY_BANDS = ["ALL", "CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"];
const SOURCES = ["ALL", "manual", "auto", "both"];

const FLAG_INFO = {
  MIXER_INTERACTION:    { pts: 50, desc: "Direct ETH flow to/from a known mixer" },
  KNOWN_MIXER_ADJACENT: { pts: 30, desc: "Within one hop of a known mixer" },
  FRESH_WALLET:         { pts: 20, desc: "Wallet created less than 30 days before flagging" },
  HIGH_VELOCITY:        { pts: 30, desc: "Unusually high transaction frequency in short window" },
  LARGE_FAN_IN:         { pts: 40, desc: "Multiple senders aggregating funds to this address" },
  CEX_EXIT:             { pts: 10, desc: "Funds sent to a centralised exchange" },
  DEFI_HOP:             { pts: 15, desc: "Funds routed through a DeFi protocol" },
  BRIDGE_USAGE:         { pts: 20, desc: "Cross-chain bridge interaction detected" },
  SANCTIONS_ADJACENT:   { pts: 60, desc: "Within 2 hops of an OFAC-sanctioned address" },
  SANCTIONS_DIRECT:     { pts: 80, desc: "Direct transaction with a sanctioned address" },
  ROUND_AMOUNT:         { pts: 10, desc: "Suspiciously round ETH amounts in transactions" },
  LAYERING:             { pts: 35, desc: "Multiple rapid redistribution hops detected" },
  WALLET_CLUSTER:       { pts: 25, desc: "Shares common inputs with other wallets" },
  TOKEN_SPOOF:          { pts: 45, desc: "Associated with a spoofed token or honeypot" },
  RAPID_DRAIN:          { pts: 35, desc: "Funds withdrawn rapidly after deposit" },
};

function priorityStyle(p) {
  switch (p) {
    case "CRITICAL": return { row: "bg-red-950/20", badge: "bg-red-700 text-red-100" };
    case "HIGH":     return { row: "bg-red-950/10", badge: "bg-red-800 text-red-200" };
    case "ELEVATED": return { row: "bg-orange-950/20", badge: "bg-orange-700 text-orange-100" };
    case "REVIEW":   return { row: "bg-yellow-950/20", badge: "bg-yellow-700 text-yellow-100" };
    default:         return { row: "", badge: "bg-green-800 text-green-100" };
  }
}

function truncAddr(a) {
  if (!a || a.length < 16) return a;
  return `${a.slice(0, 8)}…${a.slice(-4)}`;
}

function fmt(v, digits = 4) {
  const n = parseFloat(v);
  if (isNaN(n)) return v || "—";
  return n.toFixed(digits);
}

function EthBar({ ethIn, ethRetained }) {
  const total = parseFloat(ethIn) || 0;
  const retained = parseFloat(ethRetained) || 0;
  const out = Math.max(0, total - retained);
  // FIX AREA 2: Handle negative retained values (net outflow) — show percentage only if total > 0
  const pct = total > 0 ? Math.min(100, Math.max(0, (retained / total) * 100)) : 0;
  const isNetOutflow = retained < 0;

  return (
    <div className="space-y-1.5">
      <div className="w-full h-2 bg-navy-700 rounded-full overflow-hidden">
        {isNetOutflow ? (
          <div className="w-full h-full bg-amber-600/70 rounded-full" title="Net outflow (retained is negative)" />
        ) : (
          <div
            className="h-full bg-cyan-600 rounded-full"
            style={{ width: `${pct.toFixed(1)}%` }}
          />
        )}
      </div>
      <div className="flex justify-between text-xs font-mono text-slate-400">
        <span className={isNetOutflow ? "text-amber-400" : "text-cyan-400"}>
          {fmt(retained, 4)} {isNetOutflow ? "outflow" : "retained"}
        </span>
        <span className="text-slate-500">{fmt(out, 4)} out</span>
      </div>
      <div className="text-xs text-slate-500 font-mono">
        Total in: {fmt(total, 4)} ETH
      </div>
    </div>
  );
}

function ExpandedPanel({ row, onInvestigate }) {
  const [files, setFiles] = useState(null);
  const [filesLoading, setFilesLoading] = useState(true);

  useEffect(() => {
    fetch(`/api/triage/files/${row.address}`)
      .then((r) => r.json())
      .then((d) => { setFiles(d.files || []); setFilesLoading(false); })
      .catch(() => { setFiles([]); setFilesLoading(false); });
  }, [row.address]);

  return (
    <tr>
      <td colSpan={10} className="px-0 py-0 border-b border-navy-600">
        <div className="bg-navy-900/60 px-6 py-4 grid grid-cols-3 gap-6">
          {/* Column 1: Flags */}
          <div>
            <div className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-3">Flags</div>
            {row.flags.length === 0 && (
              <div className="text-xs text-slate-600">No flags</div>
            )}
            <div className="space-y-2">
              {row.flags.map((flag) => {
                const info = FLAG_INFO[flag];
                return (
                  <div key={flag} className="flex flex-col gap-0.5">
                    <div className="flex items-center gap-2">
                      <span className="text-xs px-1.5 py-0.5 rounded bg-red-900/60 text-red-300 font-mono leading-none">
                        {flag.replace(/_/g, " ")}
                      </span>
                      {info && (
                        <span className="text-xs text-slate-500 font-mono">
                          +{info.pts}pts
                        </span>
                      )}
                    </div>
                    {info && (
                      <div className="text-xs text-slate-500 pl-1">{info.desc}</div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Column 2: ETH balance bar */}
          <div>
            <div className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-3">ETH Balance</div>
            <EthBar ethIn={row.eth_in} ethRetained={row.eth_retained} />
          </div>

          {/* Column 3: Files + Investigate */}
          <div>
            <div className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-3">Files</div>
            {filesLoading && (
              <div className="text-xs text-slate-500 animate-pulse">Loading…</div>
            )}
            {!filesLoading && files !== null && files.length === 0 && (
              <div className="text-xs text-slate-600">No output files found.</div>
            )}
            {!filesLoading && files && files.length > 0 && (
              <div className="space-y-1 mb-4">
                {files.map((f) => (
                  <a
                    key={f.path}
                    href={`/api/files/${f.path}`}
                    download={f.name}
                    className="block text-xs font-mono text-cyan-400 hover:text-cyan-300 hover:underline truncate"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {f.name}
                  </a>
                ))}
              </div>
            )}
            <button
              onClick={(e) => { e.stopPropagation(); onInvestigate?.(row.address); }}
              className="mt-2 text-xs px-3 py-1.5 rounded bg-cyan-800 hover:bg-cyan-700 text-cyan-100 font-mono transition-colors"
            >
              Investigate →
            </button>
          </div>
        </div>
      </td>
    </tr>
  );
}

export default function TriageTab({ onInvestigate }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedAddress, setExpandedAddress] = useState(null);

  // Filters
  const [priorityFilter, setPriorityFilter] = useState("ALL");
  const [alertTypeFilter, setAlertTypeFilter] = useState("ALL");
  const [sourceFilter, setSourceFilter] = useState("ALL");
  const [search, setSearch] = useState("");

  const [sortKey, setSortKey] = useState("score");
  const [sortDir, setSortDir] = useState(-1); // -1 = desc

  useEffect(() => {
    fetch("/api/triage")
      .then((r) => r.json())
      .then((data) => {
          const processed = data.map((r) => {
            const flags = r.flag_rules
              ? r.flag_rules.split(/[|,;]/).map((s) => s.trim()).filter(Boolean)
              : [];
            return { ...r, flags, flag_count: flags.length };
          });
          setRows(processed);
          setLoading(false);
        })
      .catch((e) => { setError(e.message); setLoading(false); });
  }, []);

  const alertTypes = ["ALL", ...Array.from(new Set(rows.map((r) => r.alert_type).filter(Boolean)))];

  const filtered = rows.filter((r) => {
    if (priorityFilter !== "ALL" && r.priority !== priorityFilter) return false;
    if (alertTypeFilter !== "ALL" && r.alert_type !== alertTypeFilter) return false;
    if (sourceFilter !== "ALL" && r.source !== sourceFilter) return false;
    if (search) {
      const s = search.toLowerCase();
      if (
        !r.address?.toLowerCase().includes(s) &&
        !r.known_label?.toLowerCase().includes(s) &&
        !r.flag_rules?.toLowerCase().includes(s)
      ) return false;
    }
    return true;
  });

  const sorted = [...filtered].sort((a, b) => {
    const av = a[sortKey] ?? "";
    const bv = b[sortKey] ?? "";
    const an = parseFloat(av);
    const bn = parseFloat(bv);
    if (!isNaN(an) && !isNaN(bn)) return sortDir * (bn - an);
    return sortDir * String(av).localeCompare(String(bv));
  });

  function toggleSort(key) {
    if (sortKey === key) setSortDir((d) => -d);
    else { setSortKey(key); setSortDir(-1); }
  }

  function handleRowClick(address) {
    setExpandedAddress((prev) => (prev === address ? null : address));
  }

  function SortIcon({ col }) {
    if (sortKey !== col) return <ChevronUpIcon size={14} className="ml-1 text-slate-700 inline" />;
    return sortDir === -1 ? <ChevronDownIcon size={14} className="ml-1 text-cyan-400 inline" /> : <ChevronUpIcon size={14} className="ml-1 text-cyan-400 inline" />;
  }

  const Th = ({ col, label, cls = "" }) => (
    <th
      onClick={() => toggleSort(col)}
      className={`px-3 py-2.5 text-left text-xs font-semibold text-slate-400 uppercase tracking-wider cursor-pointer hover:text-slate-200 select-none ${cls}`}
    >
      {label}<SortIcon col={col} />
    </th>
  );

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Filter bar */}
      <div className="bg-navy-800 border-b border-navy-600 px-6 py-3 shrink-0 flex flex-wrap gap-3 items-center">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search address / label / flags…"
          className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-3 py-1.5 w-56 font-mono placeholder-slate-600"
        />

        <select
          value={priorityFilter}
          onChange={(e) => setPriorityFilter(e.target.value)}
          className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
        >
          {PRIORITY_BANDS.map((b) => <option key={b}>{b === "ALL" ? "All priorities" : b}</option>)}
        </select>

        <select
          value={alertTypeFilter}
          onChange={(e) => setAlertTypeFilter(e.target.value)}
          className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
        >
          {alertTypes.map((t) => <option key={t} value={t}>{t === "ALL" ? "All alert types" : t}</option>)}
        </select>

        <select
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value)}
          className="bg-navy-700 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
        >
          {SOURCES.map((s) => <option key={s} value={s}>{s === "ALL" ? "All sources" : s}</option>)}
        </select>

        <span className="text-xs text-slate-500 ml-auto">
          {sorted.length} / {rows.length} addresses
        </span>
      </div>

      {/* Table */}
      <div className="flex-1 overflow-auto">
        {loading && <div className="p-8 text-slate-500 animate-pulse">Loading triage data…</div>}

        {error && (
          <div className="m-6 bg-red-950/40 border border-red-700 rounded-lg px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        )}

        {!loading && !error && rows.length === 0 && (
          <div className="flex flex-col items-center justify-center py-24 text-slate-600">
            <ChecklistIcon size={64} />
            <div className="text-sm mt-4">No triage data yet — run triage_alerts.py first.</div>
          </div>
        )}

        {!loading && rows.length > 0 && (
          <table className="w-full border-collapse">
            <thead className="sticky top-0 bg-navy-800 border-b border-navy-600 z-10">
              <tr>
                <Th col="priority" label="Priority" />
                <Th col="score" label="Score" />
                <Th col="address" label="Address" />
                <Th col="alert_type" label="Alert type" />
                <Th col="source" label="Source" />
                <Th col="eth_in" label="ETH in" />
                <Th col="eth_retained" label="Retained" />
                <Th col="flag_count" label="Flags" />
                <Th col="triaged_at" label="Triaged at" />
                <th className="px-3 py-2.5 text-xs font-semibold text-slate-400 uppercase">Links</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((row, i) => {
                const ps = priorityStyle(row.priority);
                const isExpanded = expandedAddress === row.address;
                return (
                  <>
                    <tr
                      key={row.address || i}
                      onClick={() => handleRowClick(row.address)}
                      className={`border-b border-navy-700 hover:bg-navy-700/40 cursor-pointer ${ps.row} ${isExpanded ? "bg-navy-700/50" : ""}`}
                    >
                      <td className="px-3 py-2">
                        <span className={`text-xs px-2 py-0.5 rounded font-bold font-mono ${ps.badge}`}>
                          {row.priority || "—"}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-sm font-mono text-slate-200">
                        {fmt(row.score, 0)}
                      </td>
                      <td className="px-3 py-2">
                        <CopyAddress address={row.address}>
                          <button
                            onClick={(e) => { e.stopPropagation(); onInvestigate?.(row.address); }}
                            className="font-mono text-xs text-cyan-400 hover:text-cyan-300 hover:underline text-left"
                            title={row.address}
                          >
                            {truncAddr(row.address)}
                          </button>
                        </CopyAddress>
                        {row.known_label && row.known_label !== "Unknown" && (
                          <div className="text-xs text-yellow-500">{row.known_label}</div>
                        )}
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-400 font-mono">
                        {row.alert_type || "—"}
                      </td>
                      <td className="px-3 py-2">
                        <span className={`text-xs px-1.5 py-0.5 rounded ${
                          row.source === "both"   ? "bg-cyan-900 text-cyan-300" :
                          row.source === "auto"   ? "bg-navy-600 text-slate-400" :
                                                    "bg-slate-700 text-slate-300"
                        }`}>
                          {row.source}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-xs font-mono text-slate-300">{fmt(row.eth_in)}</td>
                      <td className={`px-3 py-2 text-xs font-mono ${parseFloat(row.eth_retained) < 0 ? "text-amber-400" : "text-slate-300"}`}>
                        {fmt(row.eth_retained)} {parseFloat(row.eth_retained) < 0 ? "↘ net out" : ""}
                      </td>
                      <td className="px-3 py-2">
                        <div
                          className="flex flex-wrap items-center gap-1 cursor-help"
                          title={(row.flags?.length > 0 ? row.flags.join("\n") : "No flags")}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {row.flag_count === 0 && <span className="text-xs text-slate-600">—</span>}
                          {row.flags?.slice(0, 2).map((f) => (
                            <span key={f} className="text-xs px-1 py-0.5 rounded bg-red-900/60 text-red-300 font-mono leading-none">
                              {f.replace(/_/g, " ")}
                            </span>
                          ))}
                          {row.flag_count > 2 && (
                            <span className="text-xs text-slate-500 font-mono">+{row.flag_count - 2}</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-500">
                        {row.triaged_at ? row.triaged_at.slice(0, 16) : "—"}
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex gap-2 items-center">
                          {row.etherscan_url && (
                            <a
                              href={row.etherscan_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-xs text-slate-500 hover:text-slate-300"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <LinkIcon size={12} />
                            </a>
                          )}
                          <button
                            onClick={(e) => { e.stopPropagation(); onInvestigate?.(row.address); }}
                            className="text-xs text-cyan-600 hover:text-cyan-400"
                          >
                            Inv
                          </button>
                          <span className="text-xs text-slate-600">
                            {isExpanded ? <ChevronUpIcon size={12} /> : <ChevronDownIcon size={12} />}
                          </span>
                        </div>
                      </td>
                    </tr>
                    {isExpanded && (
                      <ExpandedPanel key={`exp-${row.address}`} row={row} onInvestigate={onInvestigate} />
                    )}
                  </>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
