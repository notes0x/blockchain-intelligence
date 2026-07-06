import { useState, useEffect, useRef, useCallback } from "react";
import NodeIntelPanel from "./graph/NodeIntelPanel.jsx";
import { normalizeTraceIntel, normalizeSummaryIntel } from "./graph/nodeIntelNormalize.js";
import { compareIntel } from "./graph/intelCompare.js";
import { fetchInvestigationSummary } from "./graph/investigateResult.js";
import { nodeIntelHasData } from "./graph/compareHasData.js";
import { nextPollAction, hasTimedOut, planRestoredSide } from "./graph/compareInvestigate.js";
// NEW: PhasePanes — phase-aware collapsible workspace (setup/results)
import CollapsiblePane from "./panes/CollapsiblePane.jsx";
import usePhasePanes from "./panes/usePhasePanes.js";
// NEW: HomeDispatcher — compares appear in Home's Resume lane
import { recordActivity } from "./home/recentActivity.js";

/**
 * CompareTab — "show two addresses' intelligence side by side, with
 * differences highlighted." Reuses the shared NodeIntelPanel (inline
 * variant) and nodeIntelNormalize.js exactly as the Investigate view does;
 * the only new code is this tab's fetch/compose logic and the pure
 * graph/intelCompare.js diff layer. NodeIntelPanel itself is untouched —
 * differences are surfaced in a dedicated comparison strip above the two
 * panels rather than injected into the shared component, so neither of its
 * existing variants ("drawer" in the trace graph, "inline" in Investigate)
 * needs to know anything about comparison mode.
 *
 * NEW: WalletCompare — data source per address: prefer an existing
 * investigation summary, fetched by address via fetchInvestigationSummary()
 * (reads investigation_summary.json straight off disk — independent of the
 * ephemeral in-memory `jobs` dict, so this works after a server restart,
 * unlike the old job_id-through-history lookup this replaced) — it's richer
 * (USD volume, top counterparties) than the fallback. If no summary exists
 * for the address, or that fetch fails, fall back to
 * /api/node/intelligence/<address> (the same source the in-graph
 * NodeInvestigationPanel uses), with empty edges/nodes since there is no
 * loaded trace graph here — exposure/degree/tx-count simply read "—",
 * exactly like normalizeTraceIntel already degrades them elsewhere.
 *
 * hasData distinguishes "we looked and found nothing" (never investigated,
 * never labeled, no DB row at all) from "we found real data that happens to
 * be empty in some fields" — only the former gets the empty-state message
 * below instead of a hollow NodeIntelPanel full of Unknown/n/a/0%.
 *
 * NEW: CompareInvestigateInPlace — an empty side is no longer a dead end.
 * Each side runs its own real investigation (POST /api/investigate) inside
 * this tab, polls GET /api/investigate/status/<job_id> (a precise signal
 * server-side jobs — Layer 2 job management — that result-by-address alone
 * can't give, since "still running" and "failed" both read as a missing
 * summary file there), and re-normalizes into the same panel once done.
 * Jobs are server-side subprocesses (per dashboard/app.py's job model —
 * never imports the toolkit scripts directly), so they keep running
 * regardless of whether this tab stays mounted; the two addresses and any
 * in-flight {jobId, address, startedAt} per side are mirrored to
 * localStorage (COMPARE_STORAGE_KEY), the same pattern TraceTab uses for
 * 'blockchain_last_trace', so switching tabs or reloading never loses an
 * in-progress or just-completed investigation.
 */

const M = { fontFamily: "var(--font-mono)" };

const COMPARE_STORAGE_KEY = "compare_working_state";
const POLL_INTERVAL_MS = 3000;

// NEW: PhasePanes — Compare has no meaningful running phase (side jobs show
// their own in-place progress); once panels are showing, the inputs collapse
// to a strip. Manual toggles persist per phase.
const COMPARE_PANE_DEFAULTS = {
  setup:   { form: true },
  results: { form: false },
};

function loadPersisted() {
  try { return JSON.parse(localStorage.getItem(COMPARE_STORAGE_KEY) || "null"); } catch { return null; }
}
function savePersisted(state) {
  try { localStorage.setItem(COMPARE_STORAGE_KEY, JSON.stringify(state)); } catch {}
}
function clearPersisted() {
  try { localStorage.removeItem(COMPARE_STORAGE_KEY); } catch {}
}

function isValidAddress(addr) {
  return /^0x[0-9a-fA-F]{40}$/.test((addr || "").trim());
}

async function fetchAddressIntel(rawAddress) {
  const addr = rawAddress.trim();

  const summary = await fetchInvestigationSummary({ address: addr });
  if (summary) {
    return { norm: normalizeSummaryIntel(summary), source: "investigation summary", hasData: true };
  }

  try {
    const r = await fetch(`/api/node/intelligence/${addr}`);
    const apiData = r.ok ? await r.json() : null;
    return {
      norm: normalizeTraceIntel({ address: addr, apiData, edges: [], nodes: [] }),
      source: "node intelligence",
      hasData: nodeIntelHasData(apiData),
    };
  } catch {
    return {
      norm: normalizeTraceIntel({ address: addr, apiData: null, edges: [], nodes: [] }),
      source: "node intelligence",
      hasData: false,
    };
  }
}

function emptyInv() {
  return { status: "idle", jobId: null, startedAt: null, error: null };
}

// NEW: CompareInvestigateInPlace — per-side controller: owns the fetched
// intel + the investigate/poll/cancel/retry lifecycle for one Compare side.
// `persistedJob` is read once at mount (from localStorage) to seed a resumed
// poll if a job was left in flight when the tab was last unmounted.
function useCompareSide(persistedJob) {
  const [data, setData] = useState(null); // { address, norm, source, hasData }
  const [inv, setInv] = useState(() => (
    persistedJob && persistedJob.jobId
      ? { status: "investigating", jobId: persistedJob.jobId, startedAt: persistedJob.startedAt || Date.now(), error: null }
      : emptyInv()
  ));
  const addressRef = useRef(persistedJob?.address || null);

  // Restore/refresh this side for `address`: always re-check result-by-address
  // first (a job may have finished, or a server restart cleared `jobs` but
  // left the summary on disk); only fall back to resuming a poll if that
  // comes up empty and a matching in-flight job was persisted.
  const restore = useCallback(async (address) => {
    addressRef.current = address;
    const r = await fetchAddressIntel(address);
    setData({ address, ...r });
    const matchingJob = persistedJob && persistedJob.address === address ? persistedJob : null;
    const plan = planRestoredSide({ hasData: r.hasData, persistedJob: matchingJob });
    if (plan === "resume-poll") {
      setInv({ status: "investigating", jobId: matchingJob.jobId, startedAt: matchingJob.startedAt || Date.now(), error: null });
    } else {
      setInv(emptyInv());
    }
    return r;
  }, [persistedJob]);

  const start = useCallback(async (address) => {
    addressRef.current = address;
    setInv({ status: "investigating", jobId: null, startedAt: Date.now(), error: null });
    try {
      const res = await fetch("/api/investigate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ address, chain: "ethereum" }),
      });
      const body = await res.json().catch(() => ({}));
      if (res.status === 429) {
        setInv({ status: "error", jobId: null, startedAt: null, error: body.error || "Too many running jobs — try again shortly." });
        return;
      }
      if (!res.ok || !body.job_id) {
        setInv({ status: "error", jobId: null, startedAt: null, error: body.error || "Failed to start investigation." });
        return;
      }
      setInv({ status: "investigating", jobId: body.job_id, startedAt: Date.now(), error: null });
    } catch {
      setInv({ status: "error", jobId: null, startedAt: null, error: "Failed to start investigation." });
    }
  }, []);

  const cancel = useCallback(() => {
    setInv((prev) => {
      if (prev.jobId) fetch(`/api/investigate/cancel/${prev.jobId}`, { method: "POST" }).catch(() => {});
      return { status: "error", jobId: null, startedAt: null, error: "Cancelled." };
    });
  }, []);

  const retry = useCallback(() => {
    if (addressRef.current) start(addressRef.current);
  }, [start]);

  // Poll loop — runs whenever this side is "investigating" with a jobId.
  useEffect(() => {
    if (inv.status !== "investigating" || !inv.jobId) return undefined;
    let cancelled = false;
    const jobId = inv.jobId;
    const address = addressRef.current;

    async function tick() {
      let httpStatus, status;
      try {
        const r = await fetch(`/api/investigate/status/${jobId}`);
        httpStatus = r.status;
        if (r.ok) ({ status } = await r.json());
      } catch {
        httpStatus = undefined;
      }
      if (cancelled) return;

      const action = nextPollAction({ httpStatus, status });
      if (action === "poll") return;
      if (action === "failed") {
        setInv({ status: "error", jobId: null, startedAt: null, error: "Investigation failed." });
        return;
      }
      if (action === "check-address") {
        const r2 = await fetchAddressIntel(address);
        if (cancelled) return;
        if (r2.hasData) {
          setData({ address, ...r2 });
          setInv({ status: "done", jobId: null, startedAt: null, error: null });
        }
        // else: summary not readable yet (write race) — leave state as-is,
        // next tick re-checks (status will read "done"/404 again).
      }
    }

    tick();
    const id = setInterval(tick, POLL_INTERVAL_MS);
    return () => { cancelled = true; clearInterval(id); };
  }, [inv.status, inv.jobId]);

  return { data, inv, start, cancel, retry, restore, address: addressRef.current };
}

function AddressField({ label, value, onChange, onSubmit, error }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "5px", flex: 1, minWidth: "260px" }}>
      <label style={{ ...M, fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.08em" }}>{label}</label>
      <input value={value} onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") onSubmit(); }}
        placeholder="0x…" spellCheck={false}
        style={{ ...M, fontSize: "0.68rem", background: "var(--bg-input)",
          border: `1px solid ${error ? "var(--accent-red, #e53935)" : "var(--border-normal)"}`,
          borderRadius: "2px", padding: "7px 10px", color: "var(--text-primary)",
          outline: "none", boxSizing: "border-box" }} />
    </div>
  );
}

// ── Comparison summary strip ────────────────────────────────────────────

function DiffRow({ label, children }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "12px", padding: "7px 0",
      borderBottom: "1px solid var(--border-dim)" }}>
      <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.06em",
        width: "120px", flexShrink: 0, textTransform: "uppercase" }}>
        {label}
      </span>
      <div style={{ flex: 1, display: "flex", alignItems: "center", flexWrap: "wrap", gap: "10px" }}>
        {children}
      </div>
    </div>
  );
}

const naSpan = <span style={{ ...M, fontSize: "0.62rem", color: "var(--text-dim)" }}>n/a</span>;

function NumericDeltaCell({ result, fmt, signColor = true }) {
  if (!result.available) return naSpan;
  const { a, b, delta } = result;
  const deltaColor = !signColor || delta === 0 ? "var(--text-secondary)" : delta > 0 ? "#EF4444" : "#22C55E";
  return (
    <span style={{ ...M, fontSize: "0.65rem", color: "var(--text-primary)" }}>
      {fmt(a)} <span style={{ color: "var(--text-dim)" }}>→</span> {fmt(b)}{" "}
      <span style={{ color: deltaColor, fontWeight: 700 }}>
        (Δ{delta > 0 ? "+" : ""}{fmt(delta)})
      </span>
    </span>
  );
}

function MatchCell({ result, fmt, mismatchIsUrgent = false }) {
  if (!result.available) return naSpan;
  const { a, b, match } = result;
  const badgeColor = match ? "#22C55E" : (mismatchIsUrgent ? "#EF4444" : "#F59E0B");
  return (
    <span style={{ display: "flex", alignItems: "center", gap: "8px" }}>
      <span style={{ ...M, fontSize: "0.65rem", color: "var(--text-primary)" }}>{fmt(a)} vs {fmt(b)}</span>
      <span style={{ ...M, fontSize: "0.56rem", fontWeight: 700, letterSpacing: "0.05em",
        color: badgeColor, border: `1px solid ${badgeColor}`, borderRadius: "2px", padding: "1px 6px" }}>
        {match ? "MATCH" : "MISMATCH"}
      </span>
    </span>
  );
}

function abbrevAddr(a) {
  return !a || a.length < 12 ? a : `${a.slice(0, 6)}···${a.slice(-4)}`;
}

// NEW: CompareEmptyState — shown per-side when neither data source (an
// investigation summary or a DB node-intelligence row) has anything for
// this address, instead of a NodeIntelPanel full of Unknown/n/a/0% that
// reads as "we checked and it's clean" rather than "we never checked".
function EmptyIntelSide({ address, onInvestigate }) {
  return (
    <div style={{ ...M, fontSize: "0.68rem", color: "var(--text-dim)",
      border: "1px dashed var(--border-normal)", borderRadius: "2px",
      padding: "22px 16px", textAlign: "center", display: "flex",
      flexDirection: "column", gap: "10px", alignItems: "center" }}>
      <span>No intelligence yet — investigate this address first.</span>
      {onInvestigate && (
        <button onClick={() => onInvestigate(address)}
          style={{ ...M, fontSize: "0.62rem", letterSpacing: "0.06em", fontWeight: 700,
            color: "#000", background: "var(--accent-amber)", border: "none",
            borderRadius: "2px", padding: "6px 14px", cursor: "pointer" }}>
          🔍 Investigate {abbrevAddr(address)}
        </button>
      )}
    </div>
  );
}

// NEW: CompareInvestigateInPlace — in-flight progress for a side, rendered
// instead of the panel/empty-state while a job it kicked off is running.
function InvestigatingSide({ address, startedAt, now, onCancel }) {
  const elapsedSec = Math.max(0, Math.round(((now ?? Date.now()) - (startedAt || now || Date.now())) / 1000));
  const mm = String(Math.floor(elapsedSec / 60)).padStart(2, "0");
  const ss = String(elapsedSec % 60).padStart(2, "0");
  const timedOut = hasTimedOut(startedAt, now ?? Date.now());
  return (
    <div style={{ ...M, fontSize: "0.68rem", color: "var(--text-secondary)",
      border: "1px dashed var(--border-normal)", borderRadius: "2px",
      padding: "22px 16px", textAlign: "center", display: "flex",
      flexDirection: "column", gap: "10px", alignItems: "center" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
        <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent-green)",
          animation: "dot-blink 0.8s ease-in-out infinite" }} />
        <span>Investigating {abbrevAddr(address)}…</span>
        <span style={{ color: "var(--text-dim)" }}>{mm}:{ss}</span>
      </div>
      <span style={{ color: "var(--text-dim)", fontSize: "0.62rem" }}>
        {timedOut ? "Still running — keep waiting or cancel." : "This can take a minute for busy wallets."}
      </span>
      <button onClick={onCancel}
        style={{ ...M, fontSize: "0.60rem", letterSpacing: "0.06em", fontWeight: 700,
          color: "var(--accent-red)", background: "rgba(229,57,53,0.08)",
          border: "1px solid rgba(229,57,53,0.3)", borderRadius: "2px", padding: "5px 12px", cursor: "pointer" }}>
        ✕ CANCEL
      </button>
    </div>
  );
}

// NEW: CompareInvestigateInPlace — error state for a side (job failed,
// timed out and was cancelled, or the POST itself failed/hit the job cap).
function ErrorSide({ address, message, onRetry }) {
  return (
    <div style={{ ...M, fontSize: "0.68rem", color: "var(--accent-red, #e53935)",
      border: "1px solid rgba(229,57,53,0.3)", background: "rgba(229,57,53,0.06)",
      borderRadius: "2px", padding: "22px 16px", textAlign: "center", display: "flex",
      flexDirection: "column", gap: "10px", alignItems: "center" }}>
      <span>{message}</span>
      <button onClick={() => onRetry(address)}
        style={{ ...M, fontSize: "0.62rem", letterSpacing: "0.06em", fontWeight: 700,
          color: "#000", background: "var(--accent-amber)", border: "none",
          borderRadius: "2px", padding: "6px 14px", cursor: "pointer" }}>
        ↻ Retry
      </button>
    </div>
  );
}

function CounterpartiesCell({ result }) {
  if (!result.available) return naSpan;
  const { shared, onlyA, onlyB } = result;
  if (shared.length === 0) {
    return (
      <span style={{ ...M, fontSize: "0.62rem", color: "var(--text-dim)" }}>
        No shared counterparties ({onlyA.length} only A · {onlyB.length} only B)
      </span>
    );
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
      <span style={{ ...M, fontSize: "0.62rem", color: "#F59E0B", fontWeight: 700 }}>
        ⚠ {shared.length} shared counterpart{shared.length === 1 ? "y" : "ies"}
      </span>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
        {shared.map((c) => (
          <span key={c.address} title={c.address}
            style={{ ...M, fontSize: "0.58rem", color: "var(--text-secondary)",
              background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
              borderRadius: "2px", padding: "2px 6px" }}>
            {c.labelA && c.labelA !== c.address ? c.labelA : abbrevAddr(c.address)}
          </span>
        ))}
      </div>
    </div>
  );
}

function ComparisonSummary({ diff }) {
  return (
    <div style={{ background: "var(--bg-card)", border: "1px solid var(--border-normal)",
      borderRadius: "2px", padding: "12px 16px" }}>
      <div style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.1em", marginBottom: "6px" }}>
        DIFFERENCES
      </div>
      <DiffRow label="Risk score">
        <NumericDeltaCell result={diff.riskScore} fmt={(v) => (v == null ? "—" : String(Math.round(v)))} />
      </DiffRow>
      <DiffRow label="Confidence">
        <NumericDeltaCell result={diff.confidence}
          fmt={(v) => (v == null ? "—" : `${Math.round(v * 100)}%`)} signColor={false} />
      </DiffRow>
      <DiffRow label="Category">
        <MatchCell result={diff.category} fmt={(v) => (v == null ? "—" : String(v).toUpperCase())} />
      </DiffRow>
      <DiffRow label="Sanctioned">
        <MatchCell result={diff.sanctioned} fmt={(v) => (v == null ? "—" : v ? "Yes" : "No")} mismatchIsUrgent />
      </DiffRow>
      <DiffRow label="Counterparties">
        <CounterpartiesCell result={diff.counterparties} />
      </DiffRow>
    </div>
  );
}

// ── Main tab ─────────────────────────────────────────────────────────────

export default function CompareTab({ onInvestigate }) {
  // NEW: CompareInvestigateInPlace — persisted working state is read once,
  // synchronously, so the address inputs restore with no loading flash.
  const persistedRef = useRef(loadPersisted());
  const persisted = persistedRef.current;

  const [addrAInput, setAddrAInput] = useState(() => persisted?.addrA ?? "");
  const [addrBInput, setAddrBInput] = useState(() => persisted?.addrB ?? "");
  const [loading, setLoading]       = useState(false);
  const [error, setError]           = useState(null);
  const [comparing, setComparing]   = useState(false); // panels are showing (a Compare has run, or state was restored)
  const [now, setNow]               = useState(() => Date.now());

  const sideA = useCompareSide(persisted?.jobs?.a ?? null);
  const sideB = useCompareSide(persisted?.jobs?.b ?? null);

  // NEW: CompareInvestigateInPlace — restore on mount: re-check each
  // persisted address (a job may have finished, or the server restarted
  // and cleared `jobs` while the summary survived on disk) and resume
  // polling anything still marked in-flight.
  useEffect(() => {
    if (persisted?.addrA && isValidAddress(persisted.addrA)) sideA.restore(persisted.addrA.trim());
    if (persisted?.addrB && isValidAddress(persisted.addrB)) sideB.restore(persisted.addrB.trim());
    if (persisted?.addrA && persisted?.addrB) setComparing(true);
    // Restore is intentionally mount-only — re-running it on every keystroke
    // in the address fields would refetch/resume against stale addresses.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // NEW: CompareInvestigateInPlace — mirror working state to localStorage
  // (mirrors TraceTab's 'blockchain_last_trace' pattern) so leaving this tab
  // never stops or loses an in-progress/completed investigation.
  useEffect(() => {
    if (!comparing) { clearPersisted(); return; }
    savePersisted({
      addrA: addrAInput,
      addrB: addrBInput,
      jobs: {
        a: sideA.inv.status === "investigating"
          ? { jobId: sideA.inv.jobId, address: sideA.address, startedAt: sideA.inv.startedAt } : null,
        b: sideB.inv.status === "investigating"
          ? { jobId: sideB.inv.jobId, address: sideB.address, startedAt: sideB.inv.startedAt } : null,
      },
    });
  }, [comparing, addrAInput, addrBInput, sideA.inv, sideB.inv, sideA.address, sideB.address]);

  // Ticks the elapsed timer while either side is investigating.
  useEffect(() => {
    if (sideA.inv.status !== "investigating" && sideB.inv.status !== "investigating") return undefined;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [sideA.inv.status, sideB.inv.status]);

  async function runCompare() {
    const a = addrAInput.trim();
    const b = addrBInput.trim();
    if (!isValidAddress(a) || !isValidAddress(b)) {
      setError("Enter two valid 0x addresses (0x + 40 hex chars).");
      return;
    }
    setLoading(true);
    setError(null);
    setComparing(true);
    // NEW: HomeDispatcher — surface this compare in Home's Resume lane.
    recordActivity({
      type: "compare",
      display: `${abbrevAddr(a)} vs ${abbrevAddr(b)}`,
    });
    try {
      await Promise.all([sideA.restore(a), sideB.restore(b)]);
    } catch {
      setError("Failed to fetch one or both addresses.");
    } finally {
      setLoading(false);
    }
  }

  const bothEmptyAndIdle = comparing && sideA.data && sideB.data
    && !sideA.data.hasData && !sideB.data.hasData
    && sideA.inv.status === "idle" && sideB.inv.status === "idle";

  function investigateBoth() {
    if (sideA.data && !sideA.data.hasData && sideA.inv.status === "idle") sideA.start(sideA.data.address);
    if (sideB.data && !sideB.data.hasData && sideB.inv.status === "idle") sideB.start(sideB.data.address);
  }

  const diff = (sideA.data && sideB.data) ? compareIntel(sideA.data.norm, sideB.data.norm) : null;

  const amberBtn = { ...M, color: "#000", background: "var(--accent-amber)",
    border: "none", borderRadius: "2px", cursor: "pointer" };

  function renderSide(side) {
    if (side.inv.status === "investigating") {
      return <InvestigatingSide address={side.address} startedAt={side.inv.startedAt} now={now} onCancel={side.cancel} />;
    }
    if (side.inv.status === "error") {
      return <ErrorSide address={side.address} message={side.inv.error || "Investigation failed."} onRetry={side.retry} />;
    }
    if (!side.data) return null;
    if (side.data.hasData) {
      return (
        <NodeIntelPanel
          variant="inline"
          intel={side.data.norm}
          address={side.data.address}
          actions={onInvestigate ? [{ key: "investigate", label: "🔍 Investigate", onClick: () => onInvestigate(side.data.address) }] : []}
        />
      );
    }
    return <EmptyIntelSide address={side.data.address} onInvestigate={(addr) => side.start(addr)} />;
  }

  // NEW: PhasePanes — inputs collapse to a strip once panels are showing;
  // the pane header carries the tab title, so no separate title row.
  const phase = comparing ? "results" : "setup";
  const { panes, toggle: togglePane } = usePhasePanes("compare", phase, COMPARE_PANE_DEFAULTS);
  const formSummary = (addrAInput || addrBInput)
    ? `${abbrevAddr(addrAInput.trim()) || "—"} vs ${abbrevAddr(addrBInput.trim()) || "—"}`
    : null;

  return (
    <div style={{ height: "100%", overflowY: "auto", padding: "20px 24px" }}>
      <CollapsiblePane
        title="COMPARE TWO ADDRESSES"
        summary={formSummary}
        open={panes.form}
        onToggle={() => togglePane("form")}
        style={{ marginBottom: "10px" }}
      >
        <div style={{ display: "flex", gap: "12px", alignItems: "flex-end", flexWrap: "wrap" }}>
          <AddressField label="ADDRESS A" value={addrAInput} onChange={setAddrAInput} onSubmit={runCompare} error={!!error} />
          <AddressField label="ADDRESS B" value={addrBInput} onChange={setAddrBInput} onSubmit={runCompare} error={!!error} />
          <button onClick={runCompare} disabled={loading}
            style={{ ...amberBtn, fontSize: "0.65rem", letterSpacing: "0.08em", fontWeight: 700,
              padding: "8px 18px", opacity: loading ? 0.6 : 1, flexShrink: 0 }}>
            {loading ? "COMPARING…" : "COMPARE"}
          </button>
        </div>
      </CollapsiblePane>

      {error && (
        <div style={{ ...M, fontSize: "0.65rem", color: "var(--accent-red, #e53935)",
          background: "rgba(229,57,53,0.07)", border: "1px solid rgba(229,57,53,0.3)",
          borderRadius: "2px", padding: "6px 10px", marginBottom: "14px" }}>
          {error}
        </div>
      )}

      {!comparing && !loading && (
        <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-dim)", marginTop: "24px" }}>
          Enter two addresses to compare their intelligence side by side.
        </div>
      )}

      {comparing && diff && (
        <div style={{ display: "flex", flexDirection: "column", gap: "16px", marginTop: "6px" }}>
          <ComparisonSummary diff={diff} />

          {bothEmptyAndIdle && (
            <div>
              <button onClick={investigateBoth}
                style={{ ...amberBtn, fontSize: "0.62rem", letterSpacing: "0.06em", fontWeight: 700, padding: "7px 16px" }}>
                🔍 Investigate both
              </button>
            </div>
          )}

          <div style={{ display: "flex", gap: "16px", flexWrap: "wrap" }}>
            <div style={{ flex: 1, minWidth: "340px", display: "flex", flexDirection: "column", gap: "6px" }}>
              {sideA.data && (
                <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)", letterSpacing: "0.06em" }}>
                  via {sideA.data.source}
                </span>
              )}
              {renderSide(sideA)}
            </div>
            <div style={{ flex: 1, minWidth: "340px", display: "flex", flexDirection: "column", gap: "6px" }}>
              {sideB.data && (
                <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)", letterSpacing: "0.06em" }}>
                  via {sideB.data.source}
                </span>
              )}
              {renderSide(sideB)}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
