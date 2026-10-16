import { useState, useEffect, useCallback } from "react";
import ControlTab     from "./components/ControlTab.jsx";
import MonitorTab     from "./components/MonitorTab.jsx";
import TriageTab      from "./components/TriageTab.jsx";
import SignalsTab     from "./components/SignalsTab.jsx";
import InvestigateTab from "./components/InvestigateTab.jsx";
import TraceTab       from "./components/TraceTab.jsx";
import CasesTab       from "./components/CasesTab.jsx";
// NEW: WalletCompare — side-by-side address intelligence comparison
import CompareTab     from "./components/CompareTab.jsx";
import LabelModal     from "./components/LabelModal.jsx";
// NEW: ActiveCase — header indicator + context hook
import ActiveCaseIndicator from "./components/ActiveCaseIndicator.jsx";
// NEW: HomeDispatcher — landing screen + recent-activity ledger
import HomeTab from "./components/HomeTab.jsx";
import { recordActivity } from "./components/home/recentActivity.js";
import { investigationIntent } from "./components/workflowNavigation.js";
import { HomeIcon, TerminalIcon, MonitorIcon, ChecklistIcon, SignalIcon, SearchIcon, NetworkIcon, FolderIcon, CompareIcon } from "./components/Icons.jsx";

const TABS = [
  { id: "home",        label: "Home",        Icon: HomeIcon },
  { id: "control",     label: "Control",     Icon: TerminalIcon },
  { id: "monitor",     label: "Monitor",     Icon: MonitorIcon },
  { id: "triage",      label: "Triage",      Icon: ChecklistIcon },
  { id: "signals",     label: "Signals",     Icon: SignalIcon },
  { id: "investigate", label: "Investigate", Icon: SearchIcon },
  { id: "trace",       label: "Trace",       Icon: NetworkIcon },
  { id: "compare",     label: "Compare",     Icon: CompareIcon },
  { id: "cases",       label: "Cases",       Icon: FolderIcon },
];

// NEW: ConnectedCases — the hash may carry a one-shot param after the tab,
// e.g. "#cases/12" (ConnectedCasesSection navigating to a specific case).
// Only the "cases" tab currently uses this; every other tab ignores it.
function parseHash() {
  const raw = window.location.hash.replace("#", "");
  const [tabPart, param] = raw.split("/");
  // NEW: HomeDispatcher — the app lands on Home, not Control.
  const tab = TABS.find((t) => t.id === tabPart)?.id ?? "home";
  return { tab, param: param || null };
}

function getHashTab() {
  return parseHash().tab;
}

function formatUTC() {
  return new Date().toUTCString().match(/\d{2}:\d{2}:\d{2}/)?.[0] ?? "--:--:--";
}

function tickerFmt(v) {
  const n = parseFloat(v);
  if (!n) return "";
  if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  return `$${n.toFixed(0)}`;
}

export default function App() {
  const [activeTab, setActiveTab]     = useState(getHashTab);
  const [status, setStatus]           = useState(null);
  const [utcTime, setUtcTime]         = useState(formatUTC);
  const [pendingCount, setPendingCount] = useState(0);

  // NEW: CollapsibleNav — icon-only rail mode for the tab sidebar (nav stays
  // usable while collapsed, unlike the work tabs' form rails). Persisted.
  const [navCollapsed, setNavCollapsed] = useState(() => {
    try { return localStorage.getItem("nav_collapsed") === "1"; } catch { return false; }
  });
  const toggleNav = useCallback(() => {
    setNavCollapsed((prev) => {
      try { localStorage.setItem("nav_collapsed", prev ? "0" : "1"); } catch {}
      return !prev;
    });
  }, []);

  const [tickerSignals, setTickerSignals] = useState([]);

  const [prefilledAddress, setPrefilledAddress]     = useState("");
  const [prefilledChain, setPrefilledChain]         = useState(null);
  const [prefilledAutoRun, setPrefilledAutoRun]     = useState(true);
  const [prefilledTab, setPrefilledTab]             = useState(null);
  // NEW: InvestigateIntelPanel — direction to auto-launch on arrival, or
  // null when arriving without a trace launch intent.
  const [prefilledAutoTrace, setPrefilledAutoTrace] = useState(null);
  const [investigateJob, setInvestigateJob]         = useState(null);
  const [traceJob, setTraceJob]                     = useState(null);
  const [caseTraceJob, setCaseTraceJob]             = useState(null);
  const [investigateLines, setInvestigateLines]     = useState([]);
  const [signalAddressFilter, setSignalAddressFilter] = useState("");
  const [signalChainFilter, setSignalChainFilter] = useState("");

  // NEW: ManualLabelling — address whose LabelModal is open (null = closed)
  const [labelModalAddress, setLabelModalAddress]   = useState(null);
  const [labelModalChain, setLabelModalChain] = useState("ethereum");
  const [labelRefreshKey, setLabelRefreshKey]       = useState(0);

  // NEW: ConnectedCases — one-shot "arrival intent" for the cases tab, e.g.
  // arriving via "#cases/12" from ConnectedCasesSection. Only ever SET here
  // (never cleared on a plain hash change with no param, to avoid a race
  // against the tab-sync effect below rewriting the hash); CasesTab clears
  // it itself once consumed, mirroring prefilledAddress/consumePrefill.
  const [preselectCaseId, setPreselectCaseId] = useState(() => parseHash().param);

  // Hash routing
  useEffect(() => {
    const onHash = () => {
      const { tab, param } = parseHash();
      setActiveTab(tab);
      if (param) setPreselectCaseId(param);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => { window.location.hash = activeTab; }, [activeTab]);

  // UTC clock — every second
  useEffect(() => {
    const id = setInterval(() => setUtcTime(formatUTC()), 1000);
    return () => clearInterval(id);
  }, []);

  // System status — every 15 s
  useEffect(() => {
    const poll = () =>
      fetch("/api/status").then((r) => r.json()).then(setStatus).catch(() => {});
    poll();
    const id = setInterval(poll, 15000);
    return () => clearInterval(id);
  }, []);

  // Pending signal count + ticker data — every 30 s
  // pending_count from /api/system/status (total pending, no score filter)
  // ticker signals from /api/signals (score-filtered subset, for display only)
  useEffect(() => {
    const poll = () =>
      Promise.all([
        fetch("/api/system/status").then((r) => r.json()).catch(() => null),
        fetch("/api/signals?status=pending&min_score=65").then((r) => r.json()).catch(() => []),
      ]).then(([sys, signals]) => {
        // NEW: SignalsPagination — API now returns envelope; extract results array
        const arr = Array.isArray(signals) ? signals : (signals?.results ?? []);
        setPendingCount(sys?.triage?.pending_count ?? arr.length);
        setTickerSignals(arr.slice(0, 5));
      });
    poll();
    const id = setInterval(poll, 30000);
    return () => clearInterval(id);
  }, []);

  // Optional trace direction launches on arrival; chain and auto-run intent
  // travel with the selected wallet to avoid guessing source identity.
  const navigateTo = useCallback((tab, address = "", autoTraceDirection = null, chain = null, autoRun = true) => {
    setPrefilledAddress(address);
    setPrefilledChain(chain || null);
    setPrefilledAutoRun(autoRun);
    setPrefilledTab(tab);
    setPrefilledAutoTrace(autoTraceDirection);
    setActiveTab(tab);
  }, []);

  const navigateToWallet = useCallback((address, chain) => {
    const intent = investigationIntent(address, chain);
    navigateTo("investigate", intent.address, null, intent.chain, intent.autoRun);
  }, [navigateTo]);

  // NEW: HomeDispatcher — record job launches into the Resume lane's ledger.
  // Both tabs call onJobStart(null) first to clear, then with the payload —
  // only the payload call is worth recording.
  const handleInvestigateJobStart = useCallback((j) => {
    setInvestigateJob(j);
    if (j?.address) recordActivity({ type: "investigate", address: j.address, chain: j.chain });
  }, []);

  const handleTraceJobStart = useCallback((j) => {
    setTraceJob(j);
    if (j?.address) recordActivity({ type: "trace", address: j.address, chain: j.chain, direction: j.direction });
  }, []);

  const consumePrefill = useCallback(() => {
    setPrefilledAddress("");
    setPrefilledChain(null);
    setPrefilledAutoRun(true);
    setPrefilledTab(null);
    setPrefilledAutoTrace(null);
  }, []);

  const handleReopenTrace = useCallback((payload, artifactId = null, caseId = null) => {
    // Carry the source snapshot's artifact id + case id so a later save can fold
    // a layout-only change back into THIS snapshot instead of duplicating it.
    setCaseTraceJob(payload ? { ...payload, __artifactId: artifactId, __caseId: caseId } : payload);
    setActiveTab("trace");
  }, []);

  const monitorRunning = status?.monitor_running ?? false;
  const activeJobs     = status?.active_jobs ?? 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", minHeight: "100vh", background: "var(--bg-page)" }}>

      {/* ── Header ─────────────────────────────────────────────────── */}
      <header
        className="scan-header"
        style={{
          display:        "flex",
          alignItems:     "center",
          justifyContent: "space-between",
          padding:        "0 20px",
          height:         "48px",
          background:     "var(--bg-card)",
          borderBottom:   "1px solid var(--border-normal)",
          flexShrink:     0,
          zIndex:         10,
        }}
      >
        {/* Wordmark */}
        <div style={{ position: "relative", zIndex: 1 }}>
          <div style={{
            fontFamily:    "var(--font-mono)",
            fontWeight:    700,
            fontSize:      "0.75rem",
            letterSpacing: "0.14em",
            color:         "var(--text-primary)",
            lineHeight:    1.1,
          }}>
            BLOCKCHAIN INTELLIGENCE
          </div>
          <div style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.60rem",
            letterSpacing: "0.08em",
            color:         "var(--text-dim)",
            lineHeight:    1,
          }}>
            v2.0 · forensics platform
          </div>
        </div>

        {/* Right status cluster */}
        <div style={{ display: "flex", alignItems: "center", gap: "20px", position: "relative", zIndex: 1 }}>
          {/* NEW: ActiveCase — "the case you're currently working in" */}
          <ActiveCaseIndicator />

          {/* NEW: ManualLabelling — always-visible global entry point.
              Opens the modal with an empty, editable address field. */}
          <button
            onClick={() => {
              setLabelModalAddress("");
              setLabelModalChain("ethereum");
            }}
            title="Label any address"
            style={{
              display:       "flex",
              alignItems:    "center",
              gap:           "5px",
              fontFamily:    "var(--font-mono)",
              fontSize:      "0.65rem",
              letterSpacing: "0.08em",
              fontWeight:    700,
              color:         "var(--accent-amber)",
              background:    "rgba(232,152,32,0.08)",
              border:        "1px solid rgba(232,152,32,0.4)",
              borderRadius:  "2px",
              padding:       "4px 10px",
              cursor:        "pointer",
              transition:    "all 0.12s",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.background = "rgba(232,152,32,0.16)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "rgba(232,152,32,0.08)"; }}
          >
            🏷 LABEL ADDRESS
          </button>

          {/* Monitor status */}
          <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
            <span style={{
              width:        "6px",
              height:       "6px",
              borderRadius: "50%",
              background:   monitorRunning ? "var(--accent-green)" : "var(--text-dim)",
              flexShrink:   0,
              boxShadow:    monitorRunning ? "0 0 6px var(--accent-green)" : "none",
            }} />
            <span style={{
              fontFamily:    "var(--font-mono)",
              fontSize:      "0.65rem",
              letterSpacing: "0.08em",
              color:         monitorRunning ? "var(--accent-green)" : "var(--text-dim)",
            }}>
              MONITOR {monitorRunning ? "ACTIVE" : "OFFLINE"}
            </span>
          </div>

          {/* Active jobs */}
          {activeJobs > 0 && (
            <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
              <span style={{
                width: "6px", height: "6px", borderRadius: "50%",
                background: "var(--accent-amber)", animation: "dot-blink 0.8s ease-in-out infinite",
              }} />
              <span style={{
                fontFamily: "var(--font-mono)", fontSize: "0.65rem", color: "var(--accent-amber)",
              }}>
                {activeJobs} JOB{activeJobs !== 1 ? "S" : ""}
              </span>
            </div>
          )}

          {/* Pending signals badge */}
          {pendingCount > 0 && (
            <div style={{ display: "flex", alignItems: "center", gap: "6px" }}>
              <span className="sig-badge">{pendingCount}</span>
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.65rem", color: "var(--text-secondary)", letterSpacing: "0.06em" }}>
                PENDING SIGNALS
              </span>
            </div>
          )}

          {/* Live signal ticker */}
          {tickerSignals.length > 0 && (() => {
            const tickerText = tickerSignals
              .map((s) => {
                const from = (s.from_entity_name || s.from_entity_name_full || "?")
                  .replace(/\.(com|io|exchange)$/i, "");
                const amt  = tickerFmt(s.amount_usd);
                const tkn  = s.token_symbol ? ` ${s.token_symbol}` : "";
                return `${from} → ${amt}${tkn}`;
              })
              .join("  ·  ");
            const full     = tickerText + "     " + tickerText;
            const duration = `${Math.max(12, Math.floor(tickerText.length * 0.18))}s`;
            return (
              <div style={{
                width:                "280px",
                overflow:             "hidden",
                maskImage:            "linear-gradient(to right, transparent, black 12%, black 88%, transparent)",
                WebkitMaskImage:      "linear-gradient(to right, transparent, black 12%, black 88%, transparent)",
                flexShrink:           0,
              }}>
                <div style={{
                  display:           "inline-block",
                  whiteSpace:        "nowrap",
                  animation:         `ticker ${duration} linear infinite`,
                  fontFamily:        "var(--font-mono)",
                  fontSize:          "11px",
                  color:             "var(--text-dim)",
                  letterSpacing:     "0.04em",
                }}>
                  {full}
                </div>
              </div>
            );
          })()}

          {/* UTC clock */}
          <div style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.72rem",
            letterSpacing: "0.06em",
            color:         "var(--text-secondary)",
            minWidth:      "80px",
            textAlign:     "right",
          }}>
            {utcTime} UTC
          </div>
        </div>
      </header>

      {/* ── Body: sidebar + content ──────────────────────────────── */}
      <div style={{ display: "flex", flex: 1, overflow: "hidden" }}>

        {/* Left sidebar nav — NEW: CollapsibleNav: collapses to an icon-only
            rail; tabs stay clickable with tooltips while collapsed. */}
        <nav style={{
          width:         navCollapsed ? "46px" : "176px",
          flexShrink:    0,
          background:    "var(--bg-card)",
          borderRight:   "1px solid var(--border-normal)",
          display:       "flex",
          flexDirection: "column",
          paddingTop:    "4px",
          overflowY:     "auto",
          overflowX:     "hidden",
          transition:    "width 0.15s ease",
        }}>
          {/* Collapse toggle */}
          <button
            onClick={toggleNav}
            title={navCollapsed ? "Expand navigation" : "Collapse navigation"}
            style={{
              display:        "flex",
              alignItems:     "center",
              justifyContent: navCollapsed ? "center" : "flex-end",
              padding:        navCollapsed ? "6px 0" : "6px 12px",
              background:     "none",
              border:         "none",
              cursor:         "pointer",
              color:          "var(--text-dim)",
              fontSize:       "0.7rem",
              lineHeight:     1,
            }}
            onMouseEnter={(e) => { e.currentTarget.style.color = "var(--text-primary)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-dim)"; }}
          >
            {navCollapsed ? "▸" : "◂"}
          </button>

          {TABS.map(({ id, label, Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                onClick={() => setActiveTab(id)}
                className={active ? "nav-tab-active" : "nav-tab-inactive"}
                title={navCollapsed ? label : undefined}
                style={{
                  display:        "flex",
                  alignItems:     "center",
                  justifyContent: navCollapsed ? "center" : "flex-start",
                  gap:            navCollapsed ? 0 : "10px",
                  padding:        navCollapsed ? "10px 0" : "10px 16px",
                  cursor:         "pointer",
                  background:     "none",
                  border:         "none",
                  borderLeft:     undefined,  // set by className
                  width:          "100%",
                  textAlign:      "left",
                  transition:     "all 0.12s",
                  position:       "relative",
                }}
              >
                <span style={{ color: active ? "var(--accent-amber)" : "var(--text-secondary)", flexShrink: 0, display: "flex" }}>
                  <Icon size={13} />
                </span>
                {!navCollapsed && (
                  <span style={{
                    fontFamily:    "var(--font-mono)",
                    fontSize:      "0.75rem",
                    letterSpacing: "0.06em",
                    fontWeight:    active ? 600 : 400,
                    whiteSpace:    "nowrap",
                  }}>
                    {label.toUpperCase()}
                  </span>
                )}
                {id === "signals" && pendingCount > 0 && (
                  navCollapsed ? (
                    <span style={{
                      position:     "absolute",
                      top:          "4px",
                      right:        "5px",
                      width:        "7px",
                      height:       "7px",
                      borderRadius: "50%",
                      background:   "var(--accent-amber)",
                    }} />
                  ) : (
                    <span className="sig-badge" style={{ marginLeft: "auto" }}>{pendingCount}</span>
                  )
                )}
              </button>
            );
          })}

          {/* Spacer + version at bottom */}
          <div style={{ flex: 1 }} />
          {!navCollapsed && (
            <div style={{
              padding:    "12px 16px",
              fontFamily: "var(--font-mono)",
              fontSize:   "0.60rem",
              color:      "var(--text-dim)",
              borderTop:  "1px solid var(--border-dim)",
              letterSpacing: "0.06em",
              whiteSpace: "nowrap",
            }}>
              CHAIN INTEL v2.0
            </div>
          )}
        </nav>

        {/* Main content */}
        <main style={{ flex: 1, overflow: "hidden" }}>
          {/* NEW: HomeDispatcher — landing screen; all data props reuse the
              polls this component already runs for the header. */}
          {activeTab === "home" && (
            <HomeTab
              status={status}
              pendingCount={pendingCount}
              tickerSignals={tickerSignals}
              onQuickAction={navigateTo}
              onLabelAddress={(address, chain = "ethereum") => {
                setLabelModalAddress(address);
                setLabelModalChain(chain);
              }}
              onNavigateToSignals={(address) => {
                setActiveTab("signals");
                setSignalAddressFilter(address || "");
                setSignalChainFilter("");
              }}
              onNavigate={setActiveTab}
            />
          )}
          {activeTab === "control" && <ControlTab />}
          {activeTab === "monitor" && (
            <MonitorTab
              onInvestigate={navigateToWallet}
              onLabelAddress={(address, chain = "ethereum") => {
                setLabelModalAddress(address);
                setLabelModalChain(chain);
              }}
            />
          )}
          {activeTab === "triage" && (
            <TriageTab
              onInvestigate={navigateToWallet}
              onNavigateToSignals={(address, chain) => {
                setActiveTab("signals");
                setSignalAddressFilter(address);
                setSignalChainFilter(chain || "");
              }}
              onLabelAddress={(address, chain = "ethereum") => {
                setLabelModalAddress(address);
                setLabelModalChain(chain);
              }}
            />
          )}
          {activeTab === "signals" && (
            <SignalsTab
              key={labelRefreshKey}
              onInvestigate={navigateToWallet}
              signalAddressFilter={signalAddressFilter}
              signalChainFilter={signalChainFilter}
              onClearAddressFilter={() => { setSignalAddressFilter(""); setSignalChainFilter(""); }}
              onLabelAddress={(address, chain = "ethereum") => {
                setLabelModalAddress(address);
                setLabelModalChain(chain);
              }}
            />
          )}
          {activeTab === "investigate" && (
            <InvestigateTab
              job={investigateJob}
              onJobStart={handleInvestigateJobStart}
              prefillAddress={prefilledTab === "investigate" ? prefilledAddress : ""}
              prefillChain={prefilledTab === "investigate" ? prefilledChain : null}
              autoRunPrefill={prefilledTab === "investigate" ? prefilledAutoRun : true}
              onConsumed={consumePrefill}
              onTrace={(addr, dir, chain) => navigateTo("trace", addr, dir, chain)}
              lines={investigateLines}
              onLinesUpdate={setInvestigateLines}
              onLabelAddress={(address, chain = "ethereum") => {
                setLabelModalAddress(address);
                setLabelModalChain(chain);
              }}
            />
          )}
          {activeTab === "trace" && (
            <TraceTab
              job={traceJob}
              onJobStart={handleTraceJobStart}
              prefillAddress={prefilledTab === "trace" ? prefilledAddress : ""}
              prefillChain={prefilledTab === "trace" ? prefilledChain : null}
              autoTraceDirection={prefilledTab === "trace" ? prefilledAutoTrace : null}
              onConsumed={consumePrefill}
              onInvestigate={navigateToWallet}
              caseSnapshot={caseTraceJob}
              onCaseSnapshotConsumed={() => setCaseTraceJob(null)}
            />
          )}
          {activeTab === "compare" && (
            <CompareTab onInvestigate={(addr) => navigateTo("investigate", addr)} />
          )}
          {activeTab === "cases" && (
            <CasesTab
              onInvestigate={navigateToWallet}
              onReopenTrace={handleReopenTrace}
              preselectCaseId={preselectCaseId}
              onCaseIdConsumed={() => setPreselectCaseId(null)}
            />
          )}
        </main>
      </div>

      {/* NEW: ManualLabelling — floating label modal over any tab.
          Guard on !== null so the global header button (empty address) opens it too. */}
      {labelModalAddress !== null && (
        <LabelModal
          address={labelModalAddress}
          chain={labelModalChain}
          onSave={() => {
            setLabelModalAddress(null);
            // Bump the key so the Signals tab remounts and picks up the new
            // label on its next fetch.
            setLabelRefreshKey((k) => k + 1);
          }}
          onClose={() => setLabelModalAddress(null)}
        />
      )}
    </div>
  );
}
