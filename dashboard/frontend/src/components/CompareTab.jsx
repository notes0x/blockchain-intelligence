import { useState } from "react";
import NodeIntelPanel from "./graph/NodeIntelPanel.jsx";
import { normalizeTraceIntel, normalizeSummaryIntel } from "./graph/nodeIntelNormalize.js";
import { compareIntel } from "./graph/intelCompare.js";
import { fetchInvestigationSummary } from "./graph/investigateResult.js";
import { nodeIntelHasData } from "./graph/compareHasData.js";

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
 */

const M = { fontFamily: "var(--font-mono)" };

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
  const [addrAInput, setAddrAInput] = useState("");
  const [addrBInput, setAddrBInput] = useState("");
  const [loading, setLoading]       = useState(false);
  const [error, setError]           = useState(null);
  const [result, setResult]         = useState(null); // { addrA, addrB, intelA, intelB, sourceA, sourceB }

  async function runCompare() {
    const a = addrAInput.trim();
    const b = addrBInput.trim();
    if (!isValidAddress(a) || !isValidAddress(b)) {
      setError("Enter two valid 0x addresses (0x + 40 hex chars).");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [ra, rb] = await Promise.all([fetchAddressIntel(a), fetchAddressIntel(b)]);
      setResult({
        addrA: a, addrB: b,
        intelA: ra.norm, intelB: rb.norm,
        sourceA: ra.source, sourceB: rb.source,
        hasDataA: ra.hasData, hasDataB: rb.hasData,
      });
    } catch {
      setError("Failed to fetch one or both addresses.");
    } finally {
      setLoading(false);
    }
  }

  const diff = result ? compareIntel(result.intelA, result.intelB) : null;

  const amberBtn = { ...M, color: "#000", background: "var(--accent-amber)",
    border: "none", borderRadius: "2px", cursor: "pointer" };

  return (
    <div style={{ height: "100%", overflowY: "auto", padding: "20px 24px" }}>
      <div style={{ ...M, fontSize: "0.60rem", color: "var(--text-secondary)", letterSpacing: "0.12em", marginBottom: "14px" }}>
        COMPARE TWO ADDRESSES
      </div>

      <div style={{ display: "flex", gap: "12px", alignItems: "flex-end", flexWrap: "wrap", marginBottom: "10px" }}>
        <AddressField label="ADDRESS A" value={addrAInput} onChange={setAddrAInput} onSubmit={runCompare} error={!!error} />
        <AddressField label="ADDRESS B" value={addrBInput} onChange={setAddrBInput} onSubmit={runCompare} error={!!error} />
        <button onClick={runCompare} disabled={loading}
          style={{ ...amberBtn, fontSize: "0.65rem", letterSpacing: "0.08em", fontWeight: 700,
            padding: "8px 18px", opacity: loading ? 0.6 : 1, flexShrink: 0 }}>
          {loading ? "COMPARING…" : "COMPARE"}
        </button>
      </div>

      {error && (
        <div style={{ ...M, fontSize: "0.65rem", color: "var(--accent-red, #e53935)",
          background: "rgba(229,57,53,0.07)", border: "1px solid rgba(229,57,53,0.3)",
          borderRadius: "2px", padding: "6px 10px", marginBottom: "14px" }}>
          {error}
        </div>
      )}

      {!result && !loading && (
        <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-dim)", marginTop: "24px" }}>
          Enter two addresses to compare their intelligence side by side.
        </div>
      )}

      {result && diff && (
        <div style={{ display: "flex", flexDirection: "column", gap: "16px", marginTop: "6px" }}>
          <ComparisonSummary diff={diff} />

          <div style={{ display: "flex", gap: "16px", flexWrap: "wrap" }}>
            <div style={{ flex: 1, minWidth: "340px", display: "flex", flexDirection: "column", gap: "6px" }}>
              <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)", letterSpacing: "0.06em" }}>
                via {result.sourceA}
              </span>
              {result.hasDataA ? (
                <NodeIntelPanel
                  variant="inline"
                  intel={result.intelA}
                  address={result.addrA}
                  actions={onInvestigate ? [{ key: "investigate", label: "🔍 Investigate", onClick: () => onInvestigate(result.addrA) }] : []}
                />
              ) : (
                <EmptyIntelSide address={result.addrA} onInvestigate={onInvestigate} />
              )}
            </div>
            <div style={{ flex: 1, minWidth: "340px", display: "flex", flexDirection: "column", gap: "6px" }}>
              <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)", letterSpacing: "0.06em" }}>
                via {result.sourceB}
              </span>
              {result.hasDataB ? (
                <NodeIntelPanel
                  variant="inline"
                  intel={result.intelB}
                  address={result.addrB}
                  actions={onInvestigate ? [{ key: "investigate", label: "🔍 Investigate", onClick: () => onInvestigate(result.addrB) }] : []}
                />
              ) : (
                <EmptyIntelSide address={result.addrB} onInvestigate={onInvestigate} />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
