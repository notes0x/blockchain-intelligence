import { useState, useEffect, useCallback, useMemo } from "react";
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

const TYPE_SHORT = {
  ALL:                          "All types",
  KNOWN_ADDRESS_TRANSACTION:    "KNOWN ADDR",
  FAN_IN_DETECTED:              "FAN-IN",
  VELOCITY_ALERT:               "VELOCITY",
  SPOOF_TOKEN_SENDER:           "SPOOF TOKEN",
  SPOOF_CONTRACT_DEPLOYED:      "SPOOF CONTRACT",
};

function pluralise(n, word) {
  return `${n.toLocaleString()} ${word}${n !== 1 ? "s" : ""}`;
}

const inputStyle = {
  fontFamily:   "var(--font-mono)",
  fontSize:     "var(--text-xs)",
  color:        "var(--text-secondary)",
  background:   "var(--bg-input)",
  border:       "1px solid var(--border-normal)",
  borderRadius: "2px",
  padding:      "4px 8px",
  outline:      "none",
};

export default function MonitorTab({ onInvestigate, onLabelAddress }) {
  const [alerts, setAlerts]       = useState([]);
  const [loading, setLoading]     = useState(true);
  const [lastRefresh, setLastRefresh] = useState(null);
  const [error, setError]         = useState(null);
  const [paused, setPaused]       = useState(false);

  const [typeFilter, setTypeFilter] = useState("ALL");
  const [minEth, setMinEth]         = useState("");
  const [dateFrom, setDateFrom]     = useState("");
  const [dateTo, setDateTo]         = useState("");
  const [addressSearch, setAddressSearch] = useState("");

  const fetchAlerts = useCallback(() => {
    fetch("/api/alerts")
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((data) => { setAlerts(data); setLastRefresh(new Date()); setError(null); })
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
      if (prev) setTimeout(fetchAlerts, 0);
      return !prev;
    });
  }

  const typeCounts = alerts.reduce((acc, a) => {
    acc[a.alert_type] = (acc[a.alert_type] || 0) + 1;
    return acc;
  }, {});

  const filtered = alerts.filter((a) => {
    if (addressSearch.trim() && !JSON.stringify(a).toLowerCase().includes(addressSearch.trim().toLowerCase())) return false;
    if (typeFilter !== "ALL" && a.alert_type !== typeFilter) return false;
    if (minEth !== "") {
      const val = parseFloat(a.total_eth_received || a.value_eth || a.eth_received_window || 0);
      if (val < parseFloat(minEth)) return false;
    }
    if (dateFrom && (!a.timestamp_utc || a.timestamp_utc < dateFrom)) return false;
    if (dateTo   && (!a.timestamp_utc || a.timestamp_utc > dateTo + " 23:59:59")) return false;
    return true;
  });

  const hasFilters = typeFilter !== "ALL" || minEth || dateFrom || dateTo || addressSearch;

  const addressCounts = useMemo(() => {
    return filtered.reduce((acc, alert) => {
      const addr = alert.matched_address || alert.address || "";
      if (addr) acc[addr] = (acc[addr] || 0) + 1;
      return acc;
    }, {});
  }, [filtered]);

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", overflow: "hidden" }}>

      {/* Summary bar */}
      <div style={{
        background:   "var(--bg-elevated)",
        borderBottom: "1px solid var(--border-normal)",
        padding:      "8px 16px",
        flexShrink:   0,
        display:      "flex",
        alignItems:   "center",
        justifyContent: "space-between",
        flexWrap:     "wrap",
        gap:          "10px",
      }}>
        <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)", letterSpacing: "0.06em" }}>
            {pluralise(alerts.length, "alert")}
          </span>
          {Object.entries(typeCounts).map(([type, count]) => {
            const c = alertColor(type);
            return (
              <span key={type} className={`text-xs px-2 py-0.5 font-mono font-bold ${c.badge}`} style={{ borderRadius: "2px", letterSpacing: "0.06em", fontSize: "0.60rem" }}>
                {count} {type.replace(/_/g, " ")}
              </span>
            );
          })}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
          {paused && (
            <span style={{
              fontFamily:   "var(--font-mono)",
              fontSize:     "0.60rem",
              letterSpacing: "0.1em",
              color:        "var(--accent-amber)",
              background:   "rgba(232,152,32,0.1)",
              border:       "1px solid rgba(232,152,32,0.4)",
              borderRadius: "2px",
              padding:      "2px 8px",
            }}>
              PAUSED
            </span>
          )}
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)" }}>
            {lastRefresh
              ? `${lastRefresh.toLocaleTimeString()}${paused ? "" : " · 10s"}`
              : "Loading…"}
          </span>
          <button
            onClick={togglePause}
            style={{
              display:      "flex",
              alignItems:   "center",
              gap:          "5px",
              fontFamily:   "var(--font-mono)",
              fontSize:     "0.60rem",
              letterSpacing: "0.08em",
              color:        "var(--text-secondary)",
              background:   "none",
              border:       "1px solid var(--border-normal)",
              borderRadius: "2px",
              padding:      "3px 10px",
              cursor:       "pointer",
              transition:   "all 0.12s",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-bright)"; e.currentTarget.style.color = "var(--text-primary)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; e.currentTarget.style.color = "var(--text-secondary)"; }}
          >
            {paused ? <><PlayIcon size={10} /> RESUME</> : <><PauseIcon size={10} /> PAUSE</>}
          </button>
        </div>
      </div>

      {/* Filter bar */}
      <div style={{
        background:   "var(--bg-card)",
        borderBottom: "1px solid var(--border-dim)",
        padding:      "7px 16px",
        flexShrink:   0,
        display:      "flex",
        flexWrap:     "wrap",
        gap:          "10px",
        alignItems:   "center",
      }}>
        <input
          type="search"
          aria-label="Search wallet address in alerts"
          value={addressSearch}
          onChange={(e) => setAddressSearch(e.target.value)}
          placeholder="Search wallet address across alerts…"
          style={{ ...inputStyle, flex: "1 1 260px", minWidth: "220px" }}
        />

        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          style={inputStyle}
        >
          {ALERT_TYPES.map((t) => (
            <option key={t} value={t}>{TYPE_SHORT[t] || t}</option>
          ))}
        </select>

        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.06em" }}>MIN ETH</span>
          <input
            type="number"
            value={minEth}
            onChange={(e) => setMinEth(e.target.value)}
            placeholder="0"
            step="0.01"
            style={{ ...inputStyle, width: "72px" }}
          />
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.06em" }}>FROM</span>
          <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} style={inputStyle} />
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.06em" }}>TO</span>
          <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} style={inputStyle} />
        </div>

        {hasFilters && (
          <button
            onClick={() => { setAddressSearch(""); setTypeFilter("ALL"); setMinEth(""); setDateFrom(""); setDateTo(""); }}
            style={{
              fontFamily:   "var(--font-mono)",
              fontSize:     "0.60rem",
              letterSpacing: "0.06em",
              color:        "var(--text-secondary)",
              background:   "none",
              border:       "none",
              cursor:       "pointer",
              textDecoration: "underline",
            }}
          >
            CLEAR
          </button>
        )}

        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", marginLeft: "auto" }}>
          {filtered.length !== alerts.length && `${filtered.length} shown`}
        </span>
      </div>

      {/* Alert feed */}
      <div style={{ flex: 1, overflowY: "auto", padding: "12px 16px" }}>
        {loading && (
          <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)", animation: "dot-blink 1s ease-in-out infinite" }}>
            Loading alerts…
          </div>
        )}

        {error && (
          <div style={{
            background:   "rgba(229,57,53,0.07)",
            border:       "1px solid rgba(229,57,53,0.3)",
            borderRadius: "2px",
            padding:      "10px 14px",
            fontFamily:   "var(--font-mono)",
            fontSize:     "var(--text-xs)",
            color:        "var(--accent-red)",
          }}>
            Error: {error}
          </div>
        )}

        {!loading && !error && alerts.length === 0 && (
          <EmptyFeed message="No alerts yet — chain_monitor.py has not run or the CSV is empty." />
        )}

        {!loading && !error && alerts.length > 0 && filtered.length === 0 && (
          <EmptyFeed message={addressSearch.trim() ? "No alerts contain this wallet address." : "No alerts match the current filters."} />
        )}

        {filtered.map((alert) => (
          <AlertCard
            key={alert.alert_id || Math.random()}
            alert={alert}
            onInvestigate={onInvestigate}
            onLabelAddress={onLabelAddress}
            addressCount={addressCounts[alert.matched_address || alert.address || ""] || 1}
          />
        ))}
      </div>
    </div>
  );
}

function EmptyFeed({ message }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "80px 20px" }}>
      <div style={{ color: "var(--text-dim)", marginBottom: "12px" }}>
        <AlertIcon size={40} />
      </div>
      <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)", textAlign: "center", letterSpacing: "0.06em" }}>
        {message}
      </div>
    </div>
  );
}
