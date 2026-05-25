import { useState, useEffect, useCallback } from "react";
import AlertCard, { alertColor } from "./AlertCard.jsx";
import { PauseIcon, PlayIcon, AlertIcon } from "./Icons.jsx";

const ALERT_TYPES = [
  "ALL",
  "KNOWN_ADDRESS_TRANSACTION",
  "FAN_IN_DETECTED",
  "VELOCITY_ALERT",
  "SPOOF_TOKEN_SENDER",
  "SPOOF_CONTRACT_DEPLOYED",
];

function pluralise(n, word) {
  return `${n.toLocaleString()} ${word}${n !== 1 ? "s" : ""}`;
}

export default function MonitorTab({ onInvestigate }) {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [lastRefresh, setLastRefresh] = useState(null);
  const [error, setError] = useState(null);
  const [paused, setPaused] = useState(false);

  // Filters
  const [typeFilter, setTypeFilter] = useState("ALL");
  const [minEth, setMinEth] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const fetchAlerts = useCallback(() => {
    fetch("/api/alerts")
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((data) => {
        setAlerts(data);
        setLastRefresh(new Date());
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (paused) return;
    fetchAlerts();
    const id = setInterval(fetchAlerts, 10000);
    return () => clearInterval(id);
  }, [fetchAlerts, paused]);

  function togglePause() {
    setPaused((prev) => {
      if (prev) {
        // Resuming: fetchAlerts will be called by the useEffect above
        // but we trigger immediately here too
        setTimeout(fetchAlerts, 0);
      }
      return !prev;
    });
  }

  // Compute summary counts
  const typeCounts = alerts.reduce((acc, a) => {
    acc[a.alert_type] = (acc[a.alert_type] || 0) + 1;
    return acc;
  }, {});

  // Apply filters
  const filtered = alerts.filter((a) => {
    if (typeFilter !== "ALL" && a.alert_type !== typeFilter) return false;
    if (minEth !== "") {
      const val = parseFloat(a.total_eth_received || a.value_eth || a.eth_received_window || 0);
      if (val < parseFloat(minEth)) return false;
    }
    if (dateFrom) {
      if (!a.timestamp_utc || a.timestamp_utc < dateFrom) return false;
    }
    if (dateTo) {
      if (!a.timestamp_utc || a.timestamp_utc > dateTo + " 23:59:59") return false;
    }
    return true;
  });

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Summary bar */}
      <div className="bg-navy-800 border-b border-navy-600 px-6 py-3 shrink-0">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div className="flex gap-4 flex-wrap">
            <span className="text-sm text-slate-300 font-mono">
              {pluralise(alerts.length, "alert")} total
            </span>
            {Object.entries(typeCounts).map(([type, count]) => {
              const c = alertColor(type);
              return (
                <span
                  key={type}
                  className={`text-xs px-2 py-0.5 rounded font-mono ${c.badge}`}
                >
                  {count} {type.replace(/_/g, " ")}
                </span>
              );
            })}
          </div>
          <div className="flex items-center gap-3">
            {paused && (
              <span className="text-xs px-2 py-0.5 rounded font-mono bg-amber-700 text-amber-100 font-bold">
                Paused
              </span>
            )}
            <span className="text-xs text-slate-500">
              {lastRefresh
                ? `Refreshed ${lastRefresh.toLocaleTimeString()}${paused ? "" : " · auto-refresh 10s"}`
                : "Loading…"}
            </span>
            <button
              onClick={togglePause}
              className="text-xs px-2.5 py-1 rounded border border-navy-500 bg-navy-700 hover:bg-navy-600 text-slate-300 font-mono transition-colors flex items-center gap-1.5"
            >
              {paused ? (
                <>
                  <PlayIcon size={10} />
                  Resume
                </>
              ) : (
                <>
                  <PauseIcon size={10} />
                  Pause
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Filter bar */}
      <div className="bg-navy-900 border-b border-navy-700 px-6 py-2.5 shrink-0 flex flex-wrap gap-3 items-center">
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="bg-navy-800 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
        >
          {ALERT_TYPES.map((t) => (
            <option key={t} value={t}>{t === "ALL" ? "All types" : t}</option>
          ))}
        </select>

        <div className="flex items-center gap-1.5">
          <span className="text-xs text-slate-500">Min ETH</span>
          <input
            type="number"
            value={minEth}
            onChange={(e) => setMinEth(e.target.value)}
            placeholder="0"
            step="0.01"
            className="bg-navy-800 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 w-24 font-mono"
          />
        </div>

        <div className="flex items-center gap-1.5">
          <span className="text-xs text-slate-500">From</span>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="bg-navy-800 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
          />
        </div>

        <div className="flex items-center gap-1.5">
          <span className="text-xs text-slate-500">To</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            className="bg-navy-800 border border-navy-600 text-slate-300 text-xs rounded px-2 py-1.5 font-mono"
          />
        </div>

        {(typeFilter !== "ALL" || minEth || dateFrom || dateTo) && (
          <button
            onClick={() => { setTypeFilter("ALL"); setMinEth(""); setDateFrom(""); setDateTo(""); }}
            className="text-xs text-slate-500 hover:text-slate-300 underline"
          >
            Clear filters
          </button>
        )}

        <span className="text-xs text-slate-500 ml-auto">
          {filtered.length !== alerts.length && `${filtered.length} shown`}
        </span>
      </div>

      {/* Alert feed */}
      <div className="flex-1 overflow-y-auto px-6 py-4">
        {loading && (
          <div className="text-slate-500 text-sm animate-pulse">Loading alerts…</div>
        )}

        {error && (
          <div className="bg-red-950/40 border border-red-700 rounded-lg px-4 py-3 text-sm text-red-300">
            Error loading alerts: {error}
          </div>
        )}

        {!loading && !error && alerts.length === 0 && (
          <EmptyState message="No alerts yet — chain_monitor.py has not run or the CSV is empty." />
        )}

        {!loading && !error && alerts.length > 0 && filtered.length === 0 && (
          <EmptyState message="No alerts match the current filters." />
        )}

        {filtered.map((alert) => (
          <AlertCard
            key={alert.alert_id || Math.random()}
            alert={alert}
            onInvestigate={onInvestigate}
          />
        ))}
      </div>
    </div>
  );
}

function EmptyState({ message }) {
  return (
    <div className="flex flex-col items-center justify-center py-24 text-slate-600">
      <AlertIcon size={64} />
      <div className="text-sm mt-4">{message}</div>
    </div>
  );
}
