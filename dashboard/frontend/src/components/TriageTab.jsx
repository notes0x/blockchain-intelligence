import { useState, useEffect } from "react";

const PRIORITY_BANDS = ["ALL", "CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"];
const SOURCES = ["ALL", "manual", "auto", "both"];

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

export default function TriageTab({ onInvestigate }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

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

  function SortIcon({ col }) {
    if (sortKey !== col) return <span className="text-slate-700 ml-1">↕</span>;
    return <span className="text-cyan-400 ml-1">{sortDir === -1 ? "↓" : "↑"}</span>;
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
            <div className="text-4xl mb-4">📋</div>
            <div className="text-sm">No triage data yet — run triage_alerts.py first.</div>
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
                return (
                  <tr
                    key={row.address || i}
                    className={`border-b border-navy-700 hover:bg-navy-700/40 ${ps.row}`}
                  >
                    <td className="px-3 py-2">
                      <span className={`text-xs px-2 py-0.5 rounded font-bold font-mono ${ps.badge}`}>
                        {row.priority || "—"}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-sm font-mono text-slate-200">
                      {fmt(row.score, 1)}
                    </td>
                    <td className="px-3 py-2">
                      <button
                        onClick={() => onInvestigate?.(row.address)}
                        className="font-mono text-xs text-cyan-400 hover:text-cyan-300 hover:underline text-left"
                        title={row.address}
                      >
                        {truncAddr(row.address)}
                      </button>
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
                    <td className="px-3 py-2 text-xs font-mono text-slate-300">{fmt(row.eth_retained)}</td>
                    <td className="px-3 py-2">
                      <div
                        className="flex flex-wrap items-center gap-1 cursor-help"
                        title={(row.flags?.length > 0 ? row.flags.join("\n") : "No flags")}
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
                      <div className="flex gap-2">
                        {row.etherscan_url && (
                          <a
                            href={row.etherscan_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs text-slate-500 hover:text-slate-300"
                          >
                            ↗
                          </a>
                        )}
                        <button
                          onClick={() => onInvestigate?.(row.address)}
                          className="text-xs text-cyan-600 hover:text-cyan-400"
                        >
                          Inv
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
