import { useState, useEffect } from "react";
import CopyAddress from "./CopyAddress.jsx";
import ScoreBadge from "./ScoreBadge.jsx";
import LabelButton from "./LabelButton.jsx";
import AddToActiveCaseButton from "./AddToActiveCaseButton.jsx";
import { ChecklistIcon, ChevronDownIcon, ChevronUpIcon, LinkIcon } from "./Icons.jsx";

const PRIORITY_BANDS = ["ALL", "CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"];
const SOURCES        = ["ALL", "manual", "auto", "both"];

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
    case "CRITICAL": return { rowBg: "rgba(229,57,53,0.06)",    badge: { bg: "#b71c1c", color: "#ffcdd2" } };
    case "HIGH":     return { rowBg: "rgba(229,57,53,0.04)",    badge: { bg: "#c62828", color: "#ffcdd2" } };
    case "ELEVATED": return { rowBg: "rgba(249,115,22,0.05)",   badge: { bg: "#e65100", color: "#ffe0b2" } };
    case "REVIEW":   return { rowBg: "rgba(234,179,8,0.04)",    badge: { bg: "#f57f17", color: "#fff8e1" } };
    default:         return { rowBg: "",                         badge: { bg: "#1b5e20", color: "#c8e6c9" } };
  }
}

function sourceStyle(src) {
  if (src === "both")   return { bg: "rgba(56,189,248,0.1)",   color: "var(--accent-cyan)", border: "rgba(56,189,248,0.3)" };
  if (src === "auto")   return { bg: "rgba(255,255,255,0.04)", color: "var(--text-secondary)", border: "var(--border-dim)" };
  return                       { bg: "rgba(255,255,255,0.04)", color: "var(--text-secondary)", border: "var(--border-dim)" };
}

function fmt(v, digits = 4) {
  const n = parseFloat(v);
  return isNaN(n) ? (v || "—") : n.toFixed(digits);
}

function EthBar({ ethIn, ethRetained }) {
  const total    = parseFloat(ethIn)       || 0;
  const retained = parseFloat(ethRetained) || 0;
  const out      = Math.max(0, total - retained);
  const pct      = total > 0 ? Math.min(100, Math.max(0, (retained / total) * 100)) : 0;
  const isNetOut = retained < 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
      <div style={{ width: "100%", height: "3px", background: "var(--border-normal)", position: "relative" }}>
        {isNetOut ? (
          <div style={{ position: "absolute", inset: 0, background: "var(--accent-amber)", opacity: 0.7 }} />
        ) : (
          <div style={{ position: "absolute", left: 0, top: 0, height: "100%", width: `${pct.toFixed(1)}%`, background: "var(--accent-cyan)" }} />
        )}
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", fontFamily: "var(--font-mono)", fontSize: "0.65rem" }}>
        <span style={{ color: isNetOut ? "var(--accent-amber)" : "var(--accent-cyan)" }}>
          {fmt(retained, 4)} {isNetOut ? "outflow" : "retained"}
        </span>
        <span style={{ color: "var(--text-dim)" }}>{fmt(out, 4)} out</span>
      </div>
      <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>
        Total in: {fmt(total, 4)} ETH
      </div>
    </div>
  );
}

function ExpandedPanel({ row, onInvestigate, onNavigateToSignals, onLabelAddress }) {
  const [files, setFiles]         = useState(null);
  const [filesLoading, setFL]     = useState(true);

  useEffect(() => {
    fetch(`/api/triage/files/${row.address}`)
      .then((r) => r.json())
      .then((d) => { setFiles(d.files || []); setFL(false); })
      .catch(() => { setFiles([]); setFL(false); });
  }, [row.address]);

  const sectionLabel = (text) => (
    <div style={{
      fontFamily:    "var(--font-mono)",
      fontSize:      "0.60rem",
      letterSpacing: "0.12em",
      color:         "var(--text-secondary)",
      marginBottom:  "10px",
      paddingBottom: "4px",
      borderBottom:  "1px solid var(--border-dim)",
    }}>
      {text}
    </div>
  );

  return (
    <tr>
      <td colSpan={11} style={{ padding: 0, borderBottom: "1px solid var(--border-normal)" }}>
        <div style={{
          background: "var(--bg-elevated)",
          padding:    "16px",
          display:    "grid",
          gridTemplateColumns: "1fr 1fr 1fr",
          gap:        "24px",
        }}>
          {/* Flags */}
          <div>
            {sectionLabel("FLAGS")}
            {row.flags.length === 0 && (
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>No flags</span>
            )}
            <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
              {row.flags.map((flag) => {
                const info = FLAG_INFO[flag];
                return (
                  <div key={flag} style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                      <span style={{
                        fontFamily:  "var(--font-mono)",
                        fontSize:    "0.60rem",
                        letterSpacing: "0.06em",
                        background:  "rgba(229,57,53,0.12)",
                        color:       "var(--accent-red)",
                        border:      "1px solid rgba(229,57,53,0.3)",
                        borderRadius: "2px",
                        padding:     "1px 5px",
                      }}>
                        {flag.replace(/_/g, " ")}
                      </span>
                      {info && (
                        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>
                          +{info.pts}pts
                        </span>
                      )}
                    </div>
                    {info && (
                      <span style={{ fontFamily: "var(--font-ui)", fontSize: "0.65rem", color: "var(--text-secondary)", paddingLeft: "4px" }}>
                        {info.desc}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* ETH balance */}
          <div>
            {sectionLabel("ETH BALANCE")}
            <EthBar ethIn={row.eth_in} ethRetained={row.eth_retained} />
          </div>

          {/* Files + investigate */}
          <div>
            {sectionLabel("FILES")}
            {filesLoading && (
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>Loading…</span>
            )}
            {!filesLoading && files?.length === 0 && (
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>No output files.</span>
            )}
            {!filesLoading && files?.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: "4px", marginBottom: "12px" }}>
                {files.map((f) => (
                  <a
                    key={f.path}
                    href={`/api/files/${f.path}`}
                    download={f.name}
                    onClick={(e) => e.stopPropagation()}
                    style={{
                      fontFamily:    "var(--font-mono)",
                      fontSize:      "var(--text-xs)",
                      color:         "var(--accent-cyan)",
                      textDecoration: "none",
                      overflow:      "hidden",
                      textOverflow:  "ellipsis",
                      whiteSpace:    "nowrap",
                    }}
                    onMouseEnter={(e) => { e.currentTarget.style.textDecoration = "underline"; }}
                    onMouseLeave={(e) => { e.currentTarget.style.textDecoration = "none"; }}
                  >
                    {f.name}
                  </a>
                ))}
              </div>
            )}
            <button
              onClick={(e) => { e.stopPropagation(); onInvestigate?.(row.address, row.chain); }}
              style={{
                fontFamily:   "var(--font-mono)",
                fontSize:     "var(--text-xs)",
                letterSpacing: "0.06em",
                color:        "var(--text-secondary)",
                background:   "none",
                border:       "1px solid var(--border-normal)",
                borderRadius: "2px",
                padding:      "4px 12px",
                cursor:       "pointer",
                transition:   "all 0.12s",
                marginTop:    "8px",
              }}
              onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--accent-cyan)"; e.currentTarget.style.color = "var(--accent-cyan)"; }}
              onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-normal)"; e.currentTarget.style.color = "var(--text-secondary)"; }}
            >
              INVESTIGATE →
            </button>
            <div style={{ marginTop: "8px" }}>
              <AddToActiveCaseButton
                artifactType="triage_result"
                refId={`${row.chain || "legacy"}:${row.address.toLowerCase()}:${row.triaged_at || ""}`}
                payload={{ ...row, address: row.address, chain: row.chain }}
              />
            </div>
            <button
              onClick={(e) => { e.stopPropagation(); onNavigateToSignals?.(row.address, row.chain); }}
              style={{
                marginTop:    "8px",
                padding:      "4px 8px",
                background:   "transparent",
                border:       "1px solid var(--border-normal)",
                color:        "var(--text-secondary)",
                fontSize:     "0.75rem",
                cursor:       "pointer",
                borderRadius: "4px",
                fontFamily:   "var(--font-mono)",
                display:      "block",
              }}
            >
              View signals for this address →
            </button>
            <div style={{ marginTop: "8px" }}>
              <LabelButton address={row.address} onLabelAddress={onLabelAddress} />
            </div>
          </div>
        </div>
      </td>
    </tr>
  );
}

export default function TriageTab({ onInvestigate, onNavigateToSignals, onLabelAddress }) {
  const [rows, setRows]     = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError]   = useState(null);
  const [expandedAddress, setExpanded] = useState(null);
  const [selectedAddresses, setSelectedAddresses] = useState(new Set());
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState(null);

  const [priorityFilter,  setPriorityFilter]  = useState("ALL");
  const [alertTypeFilter, setAlertTypeFilter] = useState("ALL");
  const [sourceFilter,    setSourceFilter]    = useState("ALL");
  const [search,          setSearch]          = useState("");
  const [sortKey,         setSortKey]         = useState("score");
  const [sortDir,         setSortDir]         = useState(-1);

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
    if (priorityFilter  !== "ALL" && r.priority   !== priorityFilter)  return false;
    if (alertTypeFilter !== "ALL" && r.alert_type  !== alertTypeFilter) return false;
    if (sourceFilter    !== "ALL" && r.source      !== sourceFilter)    return false;
    if (search) {
      const s = search.toLowerCase();
      if (!r.address?.toLowerCase().includes(s) && !r.known_label?.toLowerCase().includes(s) && !r.flag_rules?.toLowerCase().includes(s)) return false;
    }
    return true;
  });

  useEffect(() => {
    const visibleAddresses = new Set(filtered.map((row) => row.address.toLowerCase()));
    setSelectedAddresses((previous) => {
      const next = new Set([...previous].filter((address) => visibleAddresses.has(address)));
      return next.size === previous.size ? previous : next;
    });
  }, [rows, priorityFilter, alertTypeFilter, sourceFilter, search]);

  function toggleAddressSelection(address) {
    const normalized = address.toLowerCase();
    setSelectedAddresses((previous) => {
      const next = new Set(previous);
      if (next.has(normalized)) next.delete(normalized);
      else next.add(normalized);
      return next;
    });
  }

  function toggleVisibleSelection() {
    setSelectedAddresses((previous) => {
      const allSelected = filtered.length > 0
        && filtered.every((row) => previous.has(row.address.toLowerCase()));
      const next = new Set(previous);
      filtered.forEach((row) => {
        const address = row.address.toLowerCase();
        if (allSelected) next.delete(address);
        else next.add(address);
      });
      return next;
    });
  }

  async function deleteTriage(payload, confirmMessage) {
    if (deleting || !window.confirm(confirmMessage)) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      const response = await fetch("/api/triage/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Could not delete triage results");
      if (payload.all) {
        setRows([]);
        setExpanded(null);
      } else {
        const deleted = new Set(payload.addresses.map((address) => address.toLowerCase()));
        setRows((previous) => previous.filter((row) => !deleted.has(row.address.toLowerCase())));
        setExpanded((previous) => previous && deleted.has(previous.toLowerCase()) ? null : previous);
      }
      setSelectedAddresses(new Set());
    } catch (deleteException) {
      setDeleteError(deleteException.message || "Could not delete triage results");
    } finally {
      setDeleting(false);
    }
  }

  function handleDeleteSelected() {
    const addresses = [...selectedAddresses];
    if (!addresses.length) return;
    deleteTriage(
      { addresses },
      `Permanently delete triage results for ${addresses.length} selected address${addresses.length === 1 ? "" : "es"} from both manual and automatic triage logs? Monitor alerts and investigation files will remain.`
    );
  }

  function handleDeleteAll() {
    const confirmation = window.prompt(
      "This permanently deletes all saved manual and automatic triage results, including rows hidden by filters. Monitor alerts, monitor state, and investigation output files will remain.\n\nType DELETE ALL TRIAGE RESULTS to continue."
    );
    if (confirmation !== "DELETE ALL TRIAGE RESULTS") return;
    deleteTriage(
      { all: true, confirm: confirmation },
      "Final confirmation: permanently delete all saved triage results?"
    );
  }

  const sorted = [...filtered].sort((a, b) => {
    const av = a[sortKey] ?? "";
    const bv = b[sortKey] ?? "";
    const an = parseFloat(av), bn = parseFloat(bv);
    if (!isNaN(an) && !isNaN(bn)) return sortDir * (bn - an);
    return sortDir * String(av).localeCompare(String(bv));
  });

  function toggleSort(key) {
    if (sortKey === key) setSortDir((d) => -d);
    else { setSortKey(key); setSortDir(-1); }
  }

  function handleRowClick(address) {
    setExpanded((prev) => (prev === address ? null : address));
  }

  const thStyle = {
    fontFamily:    "var(--font-mono)",
    fontSize:      "0.60rem",
    letterSpacing: "0.1em",
    color:         "var(--text-secondary)",
    textTransform: "uppercase",
    padding:       "7px 10px",
    textAlign:     "left",
    fontWeight:    600,
    userSelect:    "none",
    whiteSpace:    "nowrap",
    cursor:        "pointer",
    background:    "var(--bg-elevated)",
    borderBottom:  "1px solid var(--border-normal)",
    position:      "sticky",
    top:           0,
    zIndex:        5,
  };

  function SortArrow({ col }) {
    if (sortKey !== col) return <span style={{ color: "var(--border-bright)", marginLeft: "3px" }}>↕</span>;
    return <span style={{ color: "var(--accent-amber)", marginLeft: "3px" }}>{sortDir === -1 ? "↓" : "↑"}</span>;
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

  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", overflow: "hidden" }}>

      {/* Filter bar */}
      <div style={{
        background:   "var(--bg-elevated)",
        borderBottom: "1px solid var(--border-normal)",
        padding:      "7px 16px",
        flexShrink:   0,
        display:      "flex",
        flexWrap:     "wrap",
        gap:          "10px",
        alignItems:   "center",
      }}>
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search address / label / flags…"
          style={{ ...inputStyle, width: "200px" }}
        />
        <select value={priorityFilter}  onChange={(e) => setPriorityFilter(e.target.value)}  style={inputStyle}>
          {PRIORITY_BANDS.map((b) => <option key={b} value={b}>{b === "ALL" ? "All priorities" : b}</option>)}
        </select>
        <select value={alertTypeFilter} onChange={(e) => setAlertTypeFilter(e.target.value)} style={inputStyle}>
          {alertTypes.map((t) => <option key={t} value={t}>{t === "ALL" ? "All alert types" : t}</option>)}
        </select>
        <select value={sourceFilter}    onChange={(e) => setSourceFilter(e.target.value)}    style={inputStyle}>
          {SOURCES.map((s) => <option key={s} value={s}>{s === "ALL" ? "All sources" : s}</option>)}
        </select>
        <button
          type="button"
          onClick={handleDeleteSelected}
          disabled={deleting || selectedAddresses.size === 0}
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: "0.60rem",
            letterSpacing: "0.05em",
            color: selectedAddresses.size ? "#fecaca" : "var(--text-dim)",
            background: "none",
            border: "1px solid var(--border-normal)",
            borderRadius: "2px",
            padding: "4px 8px",
            cursor: deleting || selectedAddresses.size === 0 ? "not-allowed" : "pointer",
          }}
        >
          {deleting ? "DELETING…" : `DELETE SELECTED (${selectedAddresses.size})`}
        </button>
        <button
          type="button"
          onClick={handleDeleteAll}
          disabled={deleting}
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: "0.60rem",
            letterSpacing: "0.05em",
            color: "#fecaca",
            background: "rgba(220,38,38,0.08)",
            border: "1px solid rgba(220,38,38,0.45)",
            borderRadius: "2px",
            padding: "4px 8px",
            cursor: deleting ? "not-allowed" : "pointer",
          }}
        >
          CLEAR ALL TRIAGE
        </button>
        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", marginLeft: "auto" }}>
          {sorted.length} / {rows.length} addresses
        </span>
      </div>
      {deleteError && (
        <div role="alert" style={{
          color: "var(--accent-red)",
          background: "rgba(220,38,38,0.08)",
          borderBottom: "1px solid rgba(220,38,38,0.35)",
          padding: "5px 16px",
          fontFamily: "var(--font-mono)",
          fontSize: "var(--text-xs)",
        }}>
          {deleteError}
        </div>
      )}

      {/* Table */}
      <div style={{ flex: 1, overflow: "auto" }}>
        {loading && (
          <div style={{ padding: "32px", fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-dim)" }}>
            Loading triage data…
          </div>
        )}

        {error && (
          <div style={{
            margin: "16px",
            background: "rgba(229,57,53,0.07)",
            border: "1px solid rgba(229,57,53,0.3)",
            borderRadius: "2px",
            padding: "10px 14px",
            fontFamily: "var(--font-mono)",
            fontSize: "var(--text-xs)",
            color: "var(--accent-red)",
          }}>
            {error}
          </div>
        )}

        {!loading && !error && rows.length === 0 && (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: "80px 20px", color: "var(--text-dim)" }}>
            <ChecklistIcon size={48} />
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", marginTop: "16px", letterSpacing: "0.08em" }}>
              No triage data yet — run triage_alerts.py first.
            </div>
          </div>
        )}

        {!loading && rows.length > 0 && (
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th style={{ ...thStyle, cursor: "default", width: "30px", padding: "7px 4px", textAlign: "center" }}>
                  <input
                    type="checkbox"
                    aria-label="Select all visible triage addresses"
                    checked={filtered.length > 0 && filtered.every((row) => selectedAddresses.has(row.address.toLowerCase()))}
                    onChange={toggleVisibleSelection}
                    onClick={(event) => event.stopPropagation()}
                  />
                </th>
                {[
                  { col: "priority",   label: "PRIORITY" },
                  { col: "score",      label: "SCORE"    },
                  { col: "address",    label: "ADDRESS"  },
                  { col: "alert_type", label: "TYPE"     },
                  { col: "source",     label: "SRC"      },
                  { col: "eth_in",     label: "ETH IN"   },
                  { col: "eth_retained", label: "RETAINED" },
                  { col: "flag_count", label: "FLAGS"    },
                  { col: "triaged_at", label: "TRIAGED"  },
                ].map(({ col, label }) => (
                  <th key={col} onClick={() => toggleSort(col)} style={thStyle}>
                    {label}<SortArrow col={col} />
                  </th>
                ))}
                <th style={{ ...thStyle, cursor: "default" }}>LINKS</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((row, i) => {
                const ps         = priorityStyle(row.priority);
                const isExpanded = expandedAddress === row.address;
                const ss         = sourceStyle(row.source);

                return (
                  <>
                    <tr
                      key={row.address || i}
                      onClick={() => handleRowClick(row.address)}
                      style={{
                        height:       "40px",
                        background:   isExpanded ? "rgba(232,152,32,0.04)" : ps.rowBg || undefined,
                        borderBottom: "1px solid var(--border-dim)",
                        borderLeft:   isExpanded ? "2px solid var(--accent-amber)" : "2px solid transparent",
                        cursor:       "pointer",
                        transition:   "background 0.12s",
                      }}
                      onMouseEnter={(e) => { if (!isExpanded) e.currentTarget.style.background = "rgba(232,152,32,0.03)"; }}
                      onMouseLeave={(e) => { if (!isExpanded) e.currentTarget.style.background = ps.rowBg || ""; }}
                    >
                      <td style={{ padding: "6px 4px", textAlign: "center" }} onClick={(event) => event.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label={`Select triage results for ${row.address}`}
                          checked={selectedAddresses.has(row.address.toLowerCase())}
                          onChange={() => toggleAddressSelection(row.address)}
                        />
                      </td>
                      {/* Priority badge */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <span style={{
                          fontFamily:   "var(--font-mono)",
                          fontSize:     "0.60rem",
                          letterSpacing: "0.08em",
                          fontWeight:   700,
                          background:   ps.badge.bg,
                          color:        ps.badge.color,
                          borderRadius: "2px",
                          padding:      "2px 6px",
                        }}>
                          {row.priority || "—"}
                        </span>
                      </td>

                      {/* Score — ScoreBadge */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <ScoreBadge score={row.score || 0} size="sm" />
                      </td>

                      {/* Address */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <CopyAddress address={row.address}>
                          <button
                            onClick={(e) => { e.stopPropagation(); onInvestigate?.(row.address, row.chain); }}
                            style={{
                              fontFamily:   "var(--font-mono)",
                              fontSize:     "var(--text-xs)",
                              color:        "var(--accent-cyan)",
                              background:   "none",
                              border:       "none",
                              cursor:       "pointer",
                              padding:      0,
                            }}
                            title={row.address}
                          >
                            {row.address ? `${row.address.slice(0, 8)}·····${row.address.slice(-4)}` : "—"}
                          </button>
                        </CopyAddress>
                        <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.56rem", color: "var(--text-dim)", marginTop: "2px" }}>
                          {row.chain || "chain unavailable (legacy result)"}
                        </div>
                        {row.known_label && row.known_label !== "Unknown" && (
                          <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--accent-amber)", marginTop: "1px" }}>
                            {row.known_label}
                          </div>
                        )}
                      </td>

                      {/* Alert type */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.04em" }}>
                          {row.alert_type || "—"}
                        </span>
                      </td>

                      {/* Source chip */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <span style={{
                          fontFamily:   "var(--font-mono)",
                          fontSize:     "0.58rem",
                          letterSpacing: "0.08em",
                          fontWeight:   600,
                          background:   ss.bg,
                          color:        ss.color,
                          border:       `1px solid ${ss.border}`,
                          borderRadius: "2px",
                          padding:      "1px 5px",
                        }}>
                          {(row.source || "").toUpperCase()}
                        </span>
                      </td>

                      {/* ETH in */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)" }}>
                          {fmt(row.eth_in)}
                        </span>
                      </td>

                      {/* ETH retained */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <span style={{
                          fontFamily: "var(--font-mono)",
                          fontSize:   "var(--text-xs)",
                          color:      parseFloat(row.eth_retained) < 0 ? "var(--accent-amber)" : "var(--text-secondary)",
                        }}>
                          {fmt(row.eth_retained)} {parseFloat(row.eth_retained) < 0 ? "↘" : ""}
                        </span>
                      </td>

                      {/* Flags */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: "3px" }} onClick={(e) => e.stopPropagation()} title={row.flags?.join("\n")}>
                          {row.flag_count === 0 && <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>—</span>}
                          {row.flags?.slice(0, 2).map((f) => (
                            <span key={f} style={{
                              fontFamily:  "var(--font-mono)",
                              fontSize:    "0.58rem",
                              background:  "rgba(229,57,53,0.1)",
                              color:       "var(--accent-red)",
                              border:      "1px solid rgba(229,57,53,0.25)",
                              borderRadius: "2px",
                              padding:     "1px 4px",
                              letterSpacing: "0.04em",
                            }}>
                              {f.replace(/_/g, " ")}
                            </span>
                          ))}
                          {row.flag_count > 2 && (
                            <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>
                              +{row.flag_count - 2}
                            </span>
                          )}
                        </div>
                      </td>

                      {/* Triaged at */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)" }}>
                          {row.triaged_at ? row.triaged_at.slice(0, 16) : "—"}
                        </span>
                      </td>

                      {/* Links */}
                      <td style={{ padding: "6px 10px", verticalAlign: "middle" }}>
                        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
                          {row.etherscan_url && (
                            <a
                              href={row.etherscan_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              style={{ color: "var(--accent-blue)", textDecoration: "none" }}
                              onMouseEnter={(e) => { e.currentTarget.style.color = "#64a6e0"; e.currentTarget.style.textDecoration = "underline"; }}
                              onMouseLeave={(e) => { e.currentTarget.style.color = "var(--accent-blue)"; e.currentTarget.style.textDecoration = "none"; }}
                            >
                              <LinkIcon size={12} />
                            </a>
                          )}
                          <button
                            onClick={(e) => { e.stopPropagation(); onInvestigate?.(row.address, row.chain); }}
                            style={{
                              fontFamily:   "var(--font-mono)",
                              fontSize:     "0.60rem",
                              letterSpacing: "0.06em",
                              color:        "var(--accent-cyan)",
                              background:   "none",
                              border:       "none",
                              cursor:       "pointer",
                              padding:      0,
                            }}
                          >
                            INV
                          </button>
                          <span style={{ color: "var(--text-dim)" }}>
                            {isExpanded ? <ChevronUpIcon size={11} /> : <ChevronDownIcon size={11} />}
                          </span>
                        </div>
                      </td>
                    </tr>

                    {isExpanded && (
                      <ExpandedPanel key={`exp-${row.address}`} row={row} onInvestigate={onInvestigate} onNavigateToSignals={onNavigateToSignals} onLabelAddress={onLabelAddress} />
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
