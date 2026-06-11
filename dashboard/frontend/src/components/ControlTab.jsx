import { useState, useEffect, useRef, useCallback } from "react";
import LiveStream from "./LiveStream.jsx";
import { PowerIcon, StopIcon, PlayIcon, TerminalIcon, RefreshIcon } from "./Icons.jsx";

// ── Helpers ──────────────────────────────────────────────────────────

function fmtUptime(seconds) {
  if (seconds == null) return "";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function relTime(iso) {
  if (!iso) return null;
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

const inputStyle = {
  fontFamily:   "var(--font-mono)",
  fontSize:     "var(--text-xs)",
  color:        "var(--text-primary)",
  background:   "var(--bg-input)",
  border:       "1px solid var(--border-normal)",
  borderRadius: "2px",
  padding:      "5px 8px",
  outline:      "none",
  width:        "100%",
  boxSizing:    "border-box",
};

const labelStyle = {
  fontFamily:    "var(--font-mono)",
  fontSize:      "0.60rem",
  letterSpacing: "0.1em",
  color:         "var(--text-secondary)",
  textTransform: "uppercase",
  marginBottom:  "4px",
  display:       "block",
};

const descStyle = {
  fontFamily: "var(--font-ui)",
  fontSize:   "var(--text-xs)",
  color:      "var(--text-dim)",
  lineHeight: 1.5,
};

function StatusDot({ state }) {
  // state: "running" | "stopped" | "starting"
  const color =
    state === "running"  ? "var(--accent-green)" :
    state === "starting" ? "var(--accent-amber)" :
    "var(--accent-red)";
  return (
    <span style={{
      width:        "8px",
      height:       "8px",
      borderRadius: "50%",
      background:   color,
      boxShadow:    state === "running" ? `0 0 6px ${color}` : "none",
      animation:    state === "starting" ? "dot-blink 0.8s ease-in-out infinite" : "none",
      flexShrink:   0,
    }} />
  );
}

function Card({ title, dotState, headerRight, children }) {
  return (
    <div style={{
      background:   "var(--bg-card)",
      border:       "1px solid var(--border-normal)",
      borderRadius: "2px",
      overflow:     "hidden",
    }}>
      <div style={{
        display:        "flex",
        alignItems:     "center",
        gap:            "10px",
        padding:        "10px 14px",
        background:     "var(--bg-elevated)",
        borderBottom:   "1px solid var(--border-dim)",
      }}>
        <StatusDot state={dotState} />
        <span style={{
          fontFamily:    "var(--font-mono)",
          fontSize:      "0.7rem",
          letterSpacing: "0.12em",
          fontWeight:    700,
          color:         "var(--text-primary)",
        }}>
          {title}
        </span>
        <span style={{
          marginLeft:    "auto",
          fontFamily:    "var(--font-mono)",
          fontSize:      "0.65rem",
          letterSpacing: "0.06em",
          color:         dotState === "running" ? "var(--accent-green)" : "var(--text-dim)",
        }}>
          {headerRight}
        </span>
      </div>
      <div style={{ padding: "12px 14px", display: "flex", flexDirection: "column", gap: "10px" }}>
        {children}
      </div>
    </div>
  );
}

function ActionButton({ onClick, disabled, variant, children }) {
  // variant: "green" | "blue" | "red-outline" | "gray-outline"
  const base = {
    display:        "flex",
    alignItems:     "center",
    justifyContent: "center",
    gap:            "7px",
    width:          "100%",
    fontFamily:     "var(--font-mono)",
    fontSize:       "var(--text-xs)",
    letterSpacing:  "0.08em",
    fontWeight:     700,
    borderRadius:   "2px",
    padding:        "9px 0",
    cursor:         disabled ? "not-allowed" : "pointer",
    opacity:        disabled ? 0.5 : 1,
    transition:     "all 0.12s",
    border:         "none",
  };
  const variants = {
    "green":        { background: "var(--accent-green)",  color: "#000" },
    "blue":         { background: "var(--accent-blue)",   color: "#fff" },
    "red-outline":  { background: "none", color: "var(--accent-red)",
                      border: "1px solid rgba(229,57,53,0.5)" },
    "gray-outline": { background: "none", color: "var(--text-secondary)",
                      border: "1px solid var(--border-normal)" },
  };
  return (
    <button onClick={onClick} disabled={disabled} style={{ ...base, ...variants[variant] }}>
      {children}
    </button>
  );
}

function StatChip({ label, value }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
      <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", letterSpacing: "0.1em", color: "var(--text-dim)" }}>
        {label}
      </span>
      <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.9rem", fontWeight: 700, color: "var(--text-primary)" }}>
        {value}
      </span>
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────

export default function ControlTab() {
  const [sys, setSys]               = useState(null);
  const [alertCounts, setAlertCounts] = useState({ velocity: 0, fanin: 0, known: 0, spoof: 0, today: 0 });
  const [stream, setStream]         = useState(null); // {label, url, nonce}
  const [busy, setBusy]             = useState({});   // per-process action in flight
  const [errors, setErrors]         = useState({});   // per-process error message
  const [pipelineSummary, setPipelineSummary] = useState(null); // shown inline 10 s after completion

  const [catchupBlocks, setCatchupBlocks] = useState(600);
  const [hours, setHours]                 = useState(24);
  const [minUsd, setMinUsd]               = useState(500000);
  const [dryRun, setDryRun]               = useState(false);
  const [batch, setBatch]                 = useState(20);
  const [skipKnown, setSkipKnown]         = useState(true);
  const [minEth, setMinEth]               = useState(1.0);

  const prevPipelineRunning = useRef(false);
  const summaryTimer = useRef(null);

  const fetchStatus = useCallback(() => {
    fetch("/api/system/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => { if (data) setSys(data); })
      .catch(() => {});
  }, []);

  // Status poll — every 10 s
  useEffect(() => {
    fetchStatus();
    const id = setInterval(fetchStatus, 10000);
    return () => clearInterval(id);
  }, [fetchStatus]);

  // Re-attach the output stream after a page refresh: if a process is
  // already running when the first status arrives, resume its stream.
  // Runs once — afterwards the panel only changes on explicit clicks.
  const autoAttachedRef = useRef(false);
  useEffect(() => {
    if (autoAttachedRef.current || !sys) return;
    autoAttachedRef.current = true;
    if (stream) return;
    const { pipeline: p, enrichment: e, triage: t, monitor: m } = sys;
    if (p?.running && p.job_id) {
      showStream("PIPELINE RUN", `/api/system/pipeline/stream/${p.job_id}`);
    } else if (t?.running && t.job_id) {
      showStream("MANUAL TRIAGE", `/api/system/triage/stream/${t.job_id}`);
    } else if (e?.running && e.job_id) {
      showStream("ENRICHMENT", `/api/system/enrich/stream/${e.job_id}`);
    } else if (m?.running) {
      showStream("CHAIN MONITOR", "/api/system/monitor/stream/tmux%3Amonitor");
    }
  }, [sys, stream]);

  // Alert type counts for the monitor card — every 30 s
  useEffect(() => {
    const poll = () =>
      fetch("/api/alerts")
        .then((r) => (r.ok ? r.json() : []))
        .then((alerts) => {
          if (!Array.isArray(alerts)) return;
          const today = new Date().toISOString().slice(0, 10);
          const c = { velocity: 0, fanin: 0, known: 0, spoof: 0, today: 0 };
          alerts.forEach((a) => {
            if (a.alert_type === "VELOCITY_ALERT") c.velocity++;
            else if (a.alert_type === "FAN_IN_DETECTED") c.fanin++;
            else if (a.alert_type === "KNOWN_ADDRESS_TRANSACTION") c.known++;
            else if ((a.alert_type || "").startsWith("SPOOF")) c.spoof++;
            if ((a.timestamp_utc || "").startsWith(today)) c.today++;
          });
          setAlertCounts(c);
        })
        .catch(() => {});
    poll();
    const id = setInterval(poll, 30000);
    return () => clearInterval(id);
  }, []);

  // Detect pipeline completion → show inline summary for 10 s
  useEffect(() => {
    const running = sys?.pipeline?.running ?? false;
    if (prevPipelineRunning.current && !running) {
      const s = sys?.pipeline?.last_run_summary;
      if (s) {
        setPipelineSummary(s);
        clearTimeout(summaryTimer.current);
        summaryTimer.current = setTimeout(() => setPipelineSummary(null), 10000);
      }
    }
    prevPipelineRunning.current = running;
  }, [sys]);
  useEffect(() => () => clearTimeout(summaryTimer.current), []);

  function setBusyFor(key, val) {
    setBusy((prev) => ({ ...prev, [key]: val }));
  }
  function setErrorFor(key, msg) {
    setErrors((prev) => ({ ...prev, [key]: msg }));
  }

  function showStream(label, url) {
    setStream({ label, url, nonce: Date.now() });
  }

  async function post(url, body) {
    const res = await fetch(url, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function startMonitor() {
    setBusyFor("monitor", true);
    setErrorFor("monitor", null);
    try {
      const data = await post("/api/system/monitor/start", { catchup_blocks: Number(catchupBlocks) || 600 });
      showStream("CHAIN MONITOR", `/api/system/monitor/stream/${encodeURIComponent(data.job_id)}`);
      fetchStatus();
    } catch (e) {
      setErrorFor("monitor", e.message);
    } finally {
      setBusyFor("monitor", false);
    }
  }

  async function stopMonitor() {
    setBusyFor("monitor", true);
    setErrorFor("monitor", null);
    try {
      await post("/api/system/monitor/stop");
      fetchStatus();
    } catch (e) {
      setErrorFor("monitor", e.message);
    } finally {
      setBusyFor("monitor", false);
    }
  }

  async function runPipeline() {
    setBusyFor("pipeline", true);
    setErrorFor("pipeline", null);
    try {
      const data = await post("/api/system/pipeline/run", {
        hours: Number(hours) || 24,
        min_usd: Number(minUsd) || 500000,
        dry_run: dryRun,
      });
      showStream("PIPELINE RUN", `/api/system/pipeline/stream/${data.job_id}`);
      fetchStatus();
    } catch (e) {
      setErrorFor("pipeline", e.message);
    } finally {
      setBusyFor("pipeline", false);
    }
  }

  async function cancelPipeline() {
    const jobId = sys?.pipeline?.job_id;
    if (!jobId) return;
    try {
      await post(`/api/system/cancel/${jobId}`);
      fetchStatus();
    } catch {}
  }

  async function runEnrich() {
    setBusyFor("enrich", true);
    setErrorFor("enrich", null);
    try {
      const data = await post("/api/system/enrich", { batch: Number(batch) || 20 });
      showStream("ENRICHMENT", `/api/system/enrich/stream/${data.job_id}`);
      fetchStatus();
    } catch (e) {
      setErrorFor("enrich", e.message);
    } finally {
      setBusyFor("enrich", false);
    }
  }

  async function runTriage() {
    setBusyFor("triage", true);
    setErrorFor("triage", null);
    try {
      const data = await post("/api/system/triage", {
        skip_known: skipKnown,
        min_eth: Number(minEth) || 1.0,
      });
      showStream("MANUAL TRIAGE", `/api/system/triage/stream/${data.job_id}`);
      fetchStatus();
    } catch (e) {
      setErrorFor("triage", e.message);
    } finally {
      setBusyFor("triage", false);
    }
  }

  const monitor   = sys?.monitor   ?? {};
  const pipeline  = sys?.pipeline  ?? {};
  const enrich    = sys?.enrichment ?? {};
  const triage    = sys?.triage    ?? {};

  const monitorState  = busy.monitor ? "starting" : (monitor.running ? "running" : "stopped");
  const pipelineState = pipeline.running ? "running" : "stopped";
  const enrichState   = enrich.running ? "running" : "stopped";
  const triageState   = triage.running ? "running" : "stopped";

  const ErrorLine = ({ name }) => errors[name] ? (
    <div style={{
      fontFamily:   "var(--font-mono)",
      fontSize:     "var(--text-xs)",
      color:        "var(--accent-red)",
      background:   "rgba(229,57,53,0.07)",
      border:       "1px solid rgba(229,57,53,0.3)",
      borderRadius: "2px",
      padding:      "5px 9px",
    }}>
      {errors[name]}
    </div>
  ) : null;

  return (
    <div style={{ height: "100%", display: "flex", overflow: "hidden" }}>

      {/* LEFT: process cards (55%) */}
      <div style={{
        width:         "55%",
        overflowY:     "auto",
        padding:       "14px",
        display:       "flex",
        flexDirection: "column",
        gap:           "14px",
        borderRight:   "1px solid var(--border-normal)",
      }}>

        {/* ── Chain Monitor ── */}
        <Card
          title="CHAIN MONITOR"
          dotState={monitorState}
          headerRight={monitor.running ? `↑ ${fmtUptime(monitor.uptime_seconds)}` : "OFFLINE"}
        >
          {!monitor.running ? (
            <>
              <div style={descStyle}>
                Real-time block scanner. Detects fan-in, velocity, spoof tokens,
                and known address interactions.
              </div>
              <div>
                <label style={labelStyle}>Catchup blocks</label>
                <input
                  type="number" min="0" max="10000"
                  value={catchupBlocks}
                  onChange={(e) => setCatchupBlocks(e.target.value)}
                  style={{ ...inputStyle, width: "120px" }}
                />
              </div>
              <ActionButton variant="green" onClick={startMonitor} disabled={busy.monitor}>
                <PowerIcon size={11} /> START MONITOR
              </ActionButton>
            </>
          ) : (
            <>
              <div style={{ display: "flex", gap: "28px" }}>
                <StatChip label="ALERTS TODAY" value={alertCounts.today.toLocaleString()} />
                <StatChip label="TOTAL ALERTS" value={(monitor.last_alert_count ?? 0).toLocaleString()} />
                <StatChip label="UPTIME" value={fmtUptime(monitor.uptime_seconds)} />
              </div>
              <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                {[
                  ["VELOCITY", alertCounts.velocity],
                  ["FAN-IN",   alertCounts.fanin],
                  ["KNOWN",    alertCounts.known],
                  ["SPOOF",    alertCounts.spoof],
                ].map(([label, count]) => (
                  <span key={label} style={{
                    fontFamily:    "var(--font-mono)",
                    fontSize:      "0.58rem",
                    letterSpacing: "0.08em",
                    color:         "var(--text-secondary)",
                    border:        "1px solid var(--border-normal)",
                    borderRadius:  "2px",
                    padding:       "2px 7px",
                  }}>
                    {label}: <span style={{ color: "var(--text-primary)", fontWeight: 700 }}>{count}</span>
                  </span>
                ))}
              </div>
              <ActionButton variant="red-outline" onClick={stopMonitor} disabled={busy.monitor}>
                <StopIcon size={11} /> STOP MONITOR
              </ActionButton>
              <ActionButton
                variant="gray-outline"
                onClick={() => showStream("CHAIN MONITOR", "/api/system/monitor/stream/tmux%3Amonitor")}
              >
                <TerminalIcon size={11} /> VIEW OUTPUT
              </ActionButton>
            </>
          )}
          <ErrorLine name="monitor" />
        </Card>

        {/* ── Signal Pipeline ── */}
        <Card
          title="SIGNAL PIPELINE"
          dotState={pipelineState}
          headerRight={pipeline.running ? "RUNNING" : "IDLE"}
        >
          {!pipeline.running ? (
            <>
              <div style={descStyle}>
                Fetches CEX flows from Dune, classifies patterns, scores signals,
                and creates draft queue entries.
              </div>
              <div style={{ display: "flex", gap: "10px" }}>
                <div style={{ flex: 1 }}>
                  <label style={labelStyle}>Lookback hours</label>
                  <input
                    type="number" min="1" max="168"
                    value={hours}
                    onChange={(e) => setHours(e.target.value)}
                    style={inputStyle}
                  />
                </div>
                <div style={{ flex: 1 }}>
                  <label style={labelStyle}>Min USD</label>
                  <input
                    type="number" min="0" step="100000"
                    value={minUsd}
                    onChange={(e) => setMinUsd(e.target.value)}
                    style={inputStyle}
                  />
                </div>
              </div>
              <label style={{
                display:    "flex",
                alignItems: "center",
                gap:        "8px",
                fontFamily: "var(--font-mono)",
                fontSize:   "0.65rem",
                letterSpacing: "0.08em",
                color:      "var(--text-secondary)",
                cursor:     "pointer",
                userSelect: "none",
              }}>
                <input
                  type="checkbox"
                  checked={dryRun}
                  onChange={(e) => setDryRun(e.target.checked)}
                />
                DRY RUN
              </label>
              <ActionButton variant="blue" onClick={runPipeline} disabled={busy.pipeline}>
                <PlayIcon size={11} /> RUN PIPELINE
              </ActionButton>
              {pipelineSummary ? (
                <div style={{
                  fontFamily: "var(--font-mono)",
                  fontSize:   "var(--text-xs)",
                  color:      "var(--accent-green)",
                }}>
                  ✓ Complete: {pipelineSummary.withdrawals_processed ?? "?"} withdrawals
                  {" · "}{pipelineSummary.deposits_processed ?? "?"} deposits
                  {" · "}{pipelineSummary.signals_created ?? "?"} signals created
                </div>
              ) : (
                pipeline.last_run_at && (
                  <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.62rem", color: "var(--text-dim)" }}>
                    Last run: {relTime(pipeline.last_run_at)}
                    {pipeline.last_run_summary?.signals_created != null &&
                      ` — ${pipeline.last_run_summary.signals_created} signals created`}
                  </div>
                )
              )}
            </>
          ) : (
            <>
              <div style={{
                fontFamily: "var(--font-mono)",
                fontSize:   "var(--text-xs)",
                color:      "var(--accent-amber)",
                animation:  "dot-blink 1s ease-in-out infinite",
              }}>
                Fetching from Dune…
              </div>
              <ActionButton variant="red-outline" onClick={cancelPipeline}>
                <StopIcon size={11} /> CANCEL
              </ActionButton>
              <ActionButton
                variant="gray-outline"
                onClick={() => pipeline.job_id &&
                  showStream("PIPELINE RUN", `/api/system/pipeline/stream/${pipeline.job_id}`)}
              >
                <TerminalIcon size={11} /> VIEW OUTPUT
              </ActionButton>
            </>
          )}
          <ErrorLine name="pipeline" />
        </Card>

        {/* ── Enrichment ── */}
        <Card
          title="ENRICHMENT"
          dotState={enrichState}
          headerRight={enrich.running ? "RUNNING" : "IDLE"}
        >
          <div style={{ display: "flex", gap: "28px", alignItems: "flex-end" }}>
            <StatChip label="QUEUED ADDRESSES" value={(enrich.queue_depth ?? 0).toLocaleString()} />
            <div>
              <label style={labelStyle}>Batch size</label>
              <input
                type="number" min="1" max="200"
                value={batch}
                onChange={(e) => setBatch(e.target.value)}
                style={{ ...inputStyle, width: "90px" }}
              />
            </div>
          </div>
          {enrich.queue_depth === 0 && (
            <div style={{ fontFamily: "var(--font-mono)", fontSize: "0.62rem", color: "var(--text-dim)" }}>
              Queue empty — no addresses to enrich
            </div>
          )}
          <ActionButton
            variant="blue"
            onClick={runEnrich}
            disabled={busy.enrich || enrich.running || enrich.queue_depth === 0}
          >
            <PlayIcon size={11} /> RUN ENRICHMENT
          </ActionButton>
          <div style={descStyle}>
            Looks up Etherscan name tags for queued addresses.
          </div>
          <ErrorLine name="enrich" />
        </Card>

        {/* ── Manual Triage ── */}
        <Card
          title="MANUAL TRIAGE"
          dotState={triageState}
          headerRight={triage.running ? "RUNNING" : "IDLE"}
        >
          <div style={{ display: "flex", gap: "28px", alignItems: "flex-end" }}>
            <StatChip label="PENDING SIGNALS" value={(triage.pending_count ?? 0).toLocaleString()} />
            <label style={{
              display:    "flex",
              alignItems: "center",
              gap:        "8px",
              fontFamily: "var(--font-mono)",
              fontSize:   "0.62rem",
              letterSpacing: "0.08em",
              color:      "var(--text-secondary)",
              cursor:     "pointer",
              userSelect: "none",
              paddingBottom: "4px",
            }}>
              <input
                type="checkbox"
                checked={skipKnown}
                onChange={(e) => setSkipKnown(e.target.checked)}
              />
              SKIP KNOWN
            </label>
            <div>
              <label style={labelStyle}>Min ETH</label>
              <input
                type="number" min="0" step="0.1"
                value={minEth}
                onChange={(e) => setMinEth(e.target.value)}
                style={{ ...inputStyle, width: "90px" }}
              />
            </div>
          </div>
          <ActionButton
            variant="blue"
            onClick={runTriage}
            disabled={busy.triage || triage.running}
          >
            <PlayIcon size={11} /> RUN TRIAGE
          </ActionButton>
          <div style={descStyle}>
            Batch scores alerts from chain_monitor that auto-triage did not process.
          </div>
          <ErrorLine name="triage" />
        </Card>
      </div>

      {/* RIGHT: live output terminal (45%) */}
      <div style={{
        width:         "45%",
        overflowY:     "auto",
        padding:       "14px",
        display:       "flex",
        flexDirection: "column",
        gap:           "10px",
        background:    "var(--bg-page)",
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <span style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.65rem",
            letterSpacing: "0.12em",
            color:         "var(--text-secondary)",
            fontWeight:    700,
          }}>
            SYSTEM OUTPUT
          </span>
          {stream && (
            <span style={{
              display:       "flex",
              alignItems:    "center",
              gap:           "6px",
              fontFamily:    "var(--font-mono)",
              fontSize:      "0.58rem",
              letterSpacing: "0.08em",
              color:         "var(--accent-green)",
              border:        "1px solid rgba(52,199,89,0.3)",
              borderRadius:  "2px",
              padding:       "2px 8px",
            }}>
              <span style={{ width: "5px", height: "5px", borderRadius: "50%", background: "var(--accent-green)" }} />
              {stream.label}
            </span>
          )}
          <button
            onClick={() => setStream(null)}
            style={{
              marginLeft:    "auto",
              fontFamily:    "var(--font-mono)",
              fontSize:      "0.60rem",
              letterSpacing: "0.08em",
              color:         "var(--text-secondary)",
              background:    "none",
              border:        "1px solid var(--border-normal)",
              borderRadius:  "2px",
              padding:       "2px 9px",
              cursor:        "pointer",
            }}
          >
            CLEAR
          </button>
        </div>

        {stream ? (
          <LiveStream
            key={stream.nonce}
            url={stream.url}
            active
            maxLines={2000}
            onDone={() => fetchStatus()}
          />
        ) : (
          <div style={{
            minHeight:      "400px",
            display:        "flex",
            alignItems:     "center",
            justifyContent: "center",
            border:         "1px dashed var(--border-dim)",
            borderRadius:   "2px",
          }}>
            <span style={{
              fontFamily:    "var(--font-mono)",
              fontSize:      "var(--text-xs)",
              letterSpacing: "0.08em",
              color:         "var(--text-dim)",
            }}>
              Start a process to see live output here.
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
