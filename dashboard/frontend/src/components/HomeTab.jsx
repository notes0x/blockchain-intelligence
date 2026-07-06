import { useState, useEffect } from "react";
import ScoreBadge from "./ScoreBadge.jsx";
import { loadRecentActivity } from "./home/recentActivity.js";
import {
  TerminalIcon, MonitorIcon, ChecklistIcon, SignalIcon,
  SearchIcon, NetworkIcon, FolderIcon, CompareIcon,
} from "./Icons.jsx";

// NEW: HomeDispatcher — the landing screen. A dispatcher, not a feed: three
// lanes (Quick Start / Needs Attention / Resume), every element clickable.
// Reads only endpoints the app already calls elsewhere; recent activity and
// the remembered quick action live in localStorage. Frontend-only by design.

const M = { fontFamily: "var(--font-mono)" };

const QUICK_ACTION_KEY = "home_quick_action";

const QUICK_ACTIONS = [
  { id: "investigate",    label: "INVESTIGATE" },
  { id: "trace_forward",  label: "TRACE →" },
  { id: "trace_backward", label: "TRACE ←" },
  { id: "trace_both",     label: "TRACE ↔" },
  { id: "label",          label: "LABEL" },
];

// The action directory — the platform's capabilities, spelled out so the
// system tells the analyst what it can do instead of relying on tab names.
const ACTION_DIRECTORY = [
  { tab: "investigate", Icon: SearchIcon,    label: "Investigate", desc: "Deep single-wallet report: balance, risk flags, counterparties" },
  { tab: "trace",       Icon: NetworkIcon,   label: "Trace",       desc: "Multi-hop fund flow graph — forward, backward, or both" },
  { tab: "compare",     Icon: CompareIcon,   label: "Compare",     desc: "Two addresses' intelligence side by side, differences highlighted" },
  { tab: "signals",     Icon: SignalIcon,    label: "Signals",     desc: "Scored on-chain events awaiting review" },
  { tab: "triage",      Icon: ChecklistIcon, label: "Triage",      desc: "Work the pending queue: promote, dismiss, investigate" },
  { tab: "monitor",     Icon: MonitorIcon,   label: "Monitor",     desc: "Live chain alerts: known addresses, fan-in, velocity, spoofs" },
  { tab: "cases",       Icon: FolderIcon,    label: "Cases",       desc: "Saved investigations: snapshots, notes, timelines" },
  { tab: "control",     Icon: TerminalIcon,  label: "Control",     desc: "Run pipeline / enrichment / triage jobs, system status" },
];

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test((addr || "").trim());
}

function relativeTime(ts) {
  if (!ts) return "—";
  const diff = Date.now() - ts, mins = Math.floor(diff / 60000);
  if (mins < 1)  return "now";
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24)  return `${hrs}h`;
  const days = Math.floor(hrs / 24);
  if (days < 7)  return `${days}d`;
  return new Date(ts).toLocaleDateString();
}

// Same wallet-of-interest rule the Signals tab uses for its address filter.
function walletOf(signal) {
  return signal.pattern_type === "cex_deposit" ? signal.from_address : signal.to_address;
}

function usdFmt(v) {
  const n = parseFloat(v);
  if (!n) return "";
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  return `$${n.toFixed(0)}`;
}

const laneStyle = {
  background:   "var(--bg-card)",
  border:       "1px solid var(--border-normal)",
  borderRadius: "2px",
  padding:      "16px",
  display:      "flex",
  flexDirection: "column",
  gap:          "10px",
  minWidth:     0,
};

const laneTitleStyle = {
  ...M, fontSize: "0.60rem", letterSpacing: "0.14em",
  color: "var(--text-secondary)",
};

function RowButton({ onClick, children, title }) {
  return (
    <button
      onClick={onClick}
      title={title}
      style={{
        display: "flex", alignItems: "center", gap: "10px", width: "100%",
        textAlign: "left", padding: "8px 10px", background: "var(--bg-elevated)",
        border: "1px solid var(--border-dim)", borderRadius: "2px",
        cursor: "pointer", transition: "border-color 0.12s", minWidth: 0,
      }}
      onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-bright)"; }}
      onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-dim)"; }}
    >
      {children}
    </button>
  );
}

export default function HomeTab({
  status, pendingCount, tickerSignals,
  onQuickAction, onLabelAddress, onNavigateToSignals, onNavigate,
}) {
  const [address, setAddress] = useState("");
  const [action, setAction]   = useState(() => {
    try {
      const saved = localStorage.getItem(QUICK_ACTION_KEY);
      return QUICK_ACTIONS.some((a) => a.id === saved) ? saved : "investigate";
    } catch { return "investigate"; }
  });
  const [addrError, setAddrError] = useState(false);

  const [cases, setCases]                 = useState([]);
  const [casesUnavailable, setCasesUnavailable] = useState(false);
  const [activity, setActivity]           = useState(() => loadRecentActivity());
  const [monitorStarting, setMonitorStarting] = useState(false);
  const [monitorError, setMonitorError]   = useState(null);

  const monitorRunning = status?.monitor_running ?? false;

  useEffect(() => {
    fetch("/api/cases")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d) => setCases((d.cases ?? []).filter((c) => c.status !== "closed").slice(0, 6)))
      .catch(() => setCasesUnavailable(true));
    setActivity(loadRecentActivity());
  }, []);

  useEffect(() => {
    if (monitorRunning) { setMonitorStarting(false); setMonitorError(null); }
  }, [monitorRunning]);

  function chooseAction(id) {
    setAction(id);
    try { localStorage.setItem(QUICK_ACTION_KEY, id); } catch {}
  }

  function launch() {
    const addr = address.trim();
    if (!isValidAddress(addr)) { setAddrError(true); return; }
    setAddrError(false);
    if (action === "label") { onLabelAddress?.(addr); return; }
    if (action === "investigate") { onQuickAction?.("investigate", addr); return; }
    const dir = action.replace("trace_", ""); // forward | backward | both
    onQuickAction?.("trace", addr, dir);
  }

  async function startMonitor() {
    setMonitorStarting(true);
    setMonitorError(null);
    try {
      const r = await fetch("/api/system/monitor/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ catchup_blocks: 600 }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
      // App's /api/status poll flips monitorRunning within ~15 s; the effect
      // above clears the "starting" state when it does.
    } catch (e) {
      setMonitorStarting(false);
      setMonitorError(e.message);
    }
  }

  function resumeEntry(entry) {
    if (entry.type === "trace") {
      onQuickAction?.("trace", entry.address, entry.direction || "forward");
    } else if (entry.type === "investigate") {
      onQuickAction?.("investigate", entry.address);
    } else if (entry.type === "compare") {
      onNavigate?.("compare");
    }
  }

  const activityLabel = { trace: "TRACE", investigate: "INVEST", compare: "COMPARE" };

  return (
    <div style={{ height: "100%", overflowY: "auto", padding: "24px 28px" }}>
      <div style={{ maxWidth: "1100px", margin: "0 auto", display: "flex", flexDirection: "column", gap: "16px" }}>

        {/* ── Quick Start ─────────────────────────────────────────── */}
        <div style={laneStyle}>
          <div style={laneTitleStyle}>QUICK START</div>
          <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
            <input
              type="text"
              value={address}
              onChange={(e) => { setAddress(e.target.value); setAddrError(false); }}
              onKeyDown={(e) => e.key === "Enter" && launch()}
              placeholder="0x… paste an address"
              spellCheck={false}
              autoFocus
              style={{
                ...M, flex: 1, minWidth: "300px", fontSize: "var(--text-sm)",
                background: "var(--bg-input)",
                border: `1px solid ${addrError ? "var(--accent-red)" : "var(--border-normal)"}`,
                color: "var(--text-primary)", borderRadius: "2px",
                padding: "10px 14px", outline: "none", boxSizing: "border-box",
              }}
              onFocus={(e) => { if (!addrError) e.target.style.borderColor = "var(--border-bright)"; }}
              onBlur={(e)  => { if (!addrError) e.target.style.borderColor = "var(--border-normal)"; }}
            />
            <button
              onClick={launch}
              style={{
                ...M, fontSize: "var(--text-xs)", letterSpacing: "0.1em", fontWeight: 700,
                background: "var(--accent-amber)", color: "#000", border: "none",
                borderRadius: "2px", padding: "10px 22px", cursor: "pointer", flexShrink: 0,
              }}
              onMouseEnter={(e) => { e.currentTarget.style.background = "#d4870e"; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = "var(--accent-amber)"; }}
            >
              {QUICK_ACTIONS.find((a) => a.id === action)?.label ?? "GO"}
            </button>
          </div>
          {addrError && (
            <div style={{ ...M, fontSize: "0.65rem", color: "var(--accent-red)" }}>
              Invalid Ethereum address (0x + 40 hex chars).
            </div>
          )}
          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            {QUICK_ACTIONS.map(({ id, label }) => (
              <button
                key={id}
                onClick={() => chooseAction(id)}
                style={{
                  ...M, fontSize: "0.62rem", letterSpacing: "0.06em",
                  padding: "4px 12px", borderRadius: "2px", cursor: "pointer",
                  transition: "all 0.12s",
                  background: action === id ? "var(--accent-amber)" : "var(--bg-elevated)",
                  color:      action === id ? "#000" : "var(--text-secondary)",
                  border:     `1px solid ${action === id ? "var(--accent-amber)" : "var(--border-normal)"}`,
                  fontWeight: action === id ? 700 : 400,
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Action directory — square-ish tiles so each capability's full
              description is readable, not a one-line ellipsis. */}
          <div style={{
            display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))",
            gap: "8px", marginTop: "4px",
          }}>
            {ACTION_DIRECTORY.map(({ tab, Icon, label, desc }) => (
              <button
                key={tab}
                onClick={() => onNavigate?.(tab)}
                style={{
                  display: "flex", flexDirection: "column", alignItems: "flex-start",
                  gap: "8px", textAlign: "left", padding: "13px 14px", minHeight: "92px",
                  background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
                  borderRadius: "2px", cursor: "pointer", transition: "border-color 0.12s",
                  minWidth: 0,
                }}
                onMouseEnter={(e) => { e.currentTarget.style.borderColor = "var(--border-bright)"; }}
                onMouseLeave={(e) => { e.currentTarget.style.borderColor = "var(--border-dim)"; }}
              >
                <span style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <span style={{ color: "var(--accent-amber)", flexShrink: 0, display: "flex" }}><Icon size={15} /></span>
                  <span style={{ ...M, fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.05em", color: "var(--text-primary)" }}>
                    {label}
                  </span>
                </span>
                <span style={{ fontFamily: "var(--font-ui)", fontSize: "0.7rem", lineHeight: 1.45, color: "var(--text-secondary)" }}>
                  {desc}
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* ── Needs Attention | Resume ────────────────────────────── */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(380px, 1fr))", gap: "16px" }}>

          {/* Needs Attention */}
          <div style={laneStyle}>
            <div style={laneTitleStyle}>NEEDS ATTENTION</div>

            {/* Monitor state */}
            <div style={{
              display: "flex", alignItems: "center", gap: "10px",
              padding: "8px 10px", borderRadius: "2px",
              background: monitorRunning ? "rgba(16,185,129,0.06)" : "rgba(229,57,53,0.06)",
              border: `1px solid ${monitorRunning ? "rgba(16,185,129,0.25)" : "rgba(229,57,53,0.25)"}`,
            }}>
              <span style={{
                width: "7px", height: "7px", borderRadius: "50%", flexShrink: 0,
                background: monitorRunning ? "var(--accent-green)" : "var(--accent-red)",
                boxShadow: monitorRunning ? "0 0 6px var(--accent-green)" : "none",
              }} />
              <span style={{ ...M, fontSize: "0.68rem", letterSpacing: "0.06em", color: monitorRunning ? "var(--accent-green)" : "var(--accent-red)", flex: 1 }}>
                MONITOR {monitorRunning ? "ACTIVE" : "OFFLINE"}
              </span>
              {!monitorRunning && (
                <button
                  onClick={startMonitor}
                  disabled={monitorStarting}
                  style={{
                    ...M, fontSize: "0.60rem", letterSpacing: "0.08em", fontWeight: 700,
                    background: monitorStarting ? "var(--bg-elevated)" : "var(--accent-amber)",
                    color: monitorStarting ? "var(--text-dim)" : "#000",
                    border: "none", borderRadius: "2px", padding: "4px 12px",
                    cursor: monitorStarting ? "wait" : "pointer",
                  }}
                >
                  {monitorStarting ? "STARTING…" : "START"}
                </button>
              )}
            </div>
            {monitorError && (
              <div style={{ ...M, fontSize: "0.62rem", color: "var(--accent-red)" }}>{monitorError}</div>
            )}

            {/* Pending signals */}
            {pendingCount > 0 ? (
              <RowButton onClick={() => onNavigateToSignals?.("")}>
                <span className="sig-badge">{pendingCount}</span>
                <span style={{ ...M, fontSize: "0.68rem", color: "var(--text-primary)" }}>
                  pending signal{pendingCount !== 1 ? "s" : ""} awaiting review
                </span>
                <span style={{ ...M, fontSize: "0.62rem", color: "var(--text-dim)", marginLeft: "auto" }}>→ Signals</span>
              </RowButton>
            ) : (
              <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-dim)", padding: "4px 2px" }}>
                No pending signals.
              </div>
            )}

            {(tickerSignals ?? []).map((s, i) => {
              const wallet = walletOf(s) || "";
              const from = s.from_entity_name || s.from_entity_name_full || "unknown";
              return (
                <RowButton
                  key={s.tx_hash || i}
                  onClick={() => onNavigateToSignals?.(wallet)}
                  title={wallet}
                >
                  <ScoreBadge score={s.score} />
                  <span style={{ ...M, fontSize: "0.66rem", color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>
                    {from} → {usdFmt(s.amount_usd)}{s.token_symbol ? ` ${s.token_symbol}` : ""}
                  </span>
                  <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", flexShrink: 0 }}>
                    {wallet ? `${wallet.slice(0, 6)}…${wallet.slice(-4)}` : ""}
                  </span>
                </RowButton>
              );
            })}
          </div>

          {/* Resume */}
          <div style={laneStyle}>
            <div style={laneTitleStyle}>RESUME</div>

            {cases.length > 0 && cases.map((c) => (
              <RowButton key={c.id} onClick={() => { window.location.hash = `cases/${c.id}`; }}>
                <span style={{ color: "var(--accent-amber)", flexShrink: 0 }}><FolderIcon size={12} /></span>
                <span style={{ ...M, fontSize: "0.68rem", color: "var(--text-primary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>
                  {c.title || `Case #${c.id}`}
                </span>
                <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", flexShrink: 0 }}>
                  {c.status === "awaiting_action" ? "awaiting" : c.status}
                </span>
              </RowButton>
            ))}
            {casesUnavailable && (
              <div style={{ ...M, fontSize: "0.62rem", color: "var(--text-dim)" }}>
                Cases unavailable (database offline).
              </div>
            )}

            {activity.length > 0 && (
              <>
                <div style={{ ...laneTitleStyle, marginTop: "6px" }}>RECENT ACTIVITY</div>
                {activity.slice(0, 8).map((a, i) => (
                  <RowButton key={`${a.type}-${a.address}-${i}`} onClick={() => resumeEntry(a)} title={a.address}>
                    <span style={{
                      ...M, fontSize: "0.56rem", letterSpacing: "0.06em", fontWeight: 700,
                      color: "var(--accent-cyan)", border: "1px solid var(--border-normal)",
                      borderRadius: "2px", padding: "1px 5px", flexShrink: 0, width: "58px", textAlign: "center",
                    }}>
                      {activityLabel[a.type] || a.type?.toUpperCase()}
                    </span>
                    <span style={{ ...M, fontSize: "0.66rem", color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>
                      {a.display ?? (a.address ? `${a.address.slice(0, 10)}…${a.address.slice(-6)}` : "—")}
                      {a.direction ? `  ·  ${a.direction}` : ""}
                    </span>
                    <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", flexShrink: 0 }}>
                      {relativeTime(a.timestamp)}
                    </span>
                  </RowButton>
                ))}
              </>
            )}

            {cases.length === 0 && !casesUnavailable && activity.length === 0 && (
              <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-dim)", padding: "4px 2px" }}>
                Nothing to resume yet — run an investigation or trace and it will appear here.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
