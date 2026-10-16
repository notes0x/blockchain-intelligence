/**
 * ScoreCard — renders identity/volume/balance-sheet/risk-flag sections for
 * a completed investigation.
 *
 * NEW: StructuredReport — the primary data source is the structured
 * investigation_summary.json artifact (fetched from
 * /api/investigate/result/<jobId> once the job completes), not the
 * terminal stream. The regex-based parseLines() below only runs as a
 * last-resort fallback when that artifact is missing (older run, or the
 * Layer-1 write failed) — it no longer drives the primary render path, so
 * a print() format change in wallet_investigator.py can't silently break
 * this card anymore.
 */
import { useEffect, useState } from "react";
import { ShieldCheckIcon, ShieldSlashIcon } from "./Icons.jsx";
import { fetchInvestigationSummary } from "./graph/investigateResult.js";
import AddToActiveCaseButton from "./AddToActiveCaseButton.jsx";
import {
  balanceSheetStatusFields,
  formatEthAmount,
  formatBalanceSheetAmount,
} from "./balanceSheetDisplay.js";

function priorityFromFlags(flags) {
  if (flags.some((f) => f.severity === "critical")) return "CRITICAL";
  const highCount = flags.filter((f) => f.severity === "high").length;
  if (highCount >= 2) return "HIGH";
  if (highCount >= 1) return "ELEVATED";
  if (flags.length > 0) return "REVIEW";
  return "LOW";
}

function priorityColor(p) {
  switch (p) {
    case "CRITICAL": return "text-red-400 border-red-600 bg-red-950/40";
    case "HIGH":     return "text-red-400 border-red-700 bg-red-950/30";
    case "ELEVATED": return "text-orange-400 border-orange-700 bg-orange-950/30";
    case "REVIEW":   return "text-yellow-400 border-yellow-700 bg-yellow-950/30";
    default:         return "text-green-400 border-green-800 bg-green-950/20";
  }
}

function severityColor(s) {
  switch (s) {
    case "critical": return "bg-red-700 text-red-100";
    case "high":     return "bg-orange-700 text-orange-100";
    case "medium":   return "bg-yellow-700 text-yellow-100";
    default:         return "bg-slate-600 text-slate-100";
  }
}

function parseLines(lines) {
  const result = {
    address: "", chain: "", generated: "",
    identity: {}, activity: {}, volume: {}, balance: {},
    flags: [], counterparties: { funders: [], recipients: [] },
    sanctioned: null, graphInfo: {},
  };

  let section = "";
  let inFunders = false;
  let inRecipients = false;

  for (const line of lines) {
    const t = line.trim();

    // Header
    const addrM = t.match(/^Target\s*:\s*(.+)$/i);
    if (addrM) { result.address = addrM[1].trim(); continue; }
    const chainM = t.match(/^Chain\s*:\s*(.+)$/i);
    if (chainM) { result.chain = chainM[1].trim(); continue; }
    const genM = t.match(/^Generated\s*:\s*(.+)$/i);
    if (genM) { result.generated = genM[1].trim(); continue; }

    // Section headers
    if (/^IDENTITY$/.test(t)) { section = "identity"; inFunders = inRecipients = false; continue; }
    if (/^ACTIVITY WINDOW$/.test(t)) { section = "activity"; inFunders = inRecipients = false; continue; }
    if (/^VOLUME$/.test(t)) { section = "volume"; inFunders = inRecipients = false; continue; }
    if (/^BALANCE SHEET$/.test(t)) { section = "balance"; inFunders = inRecipients = false; continue; }
    if (/^COUNTERPARTIES$/.test(t)) { section = "counterparties"; inFunders = inRecipients = false; continue; }
    if (/^RISK FLAGS$/.test(t)) { section = "flags"; inFunders = inRecipients = false; continue; }
    if (/^SANCTIONS SCREENING$/.test(t)) { section = "sanctions"; inFunders = inRecipients = false; continue; }
    if (/^GRAPH SUMMARY$/.test(t)) { section = "graph"; inFunders = inRecipients = false; continue; }

    if (section === "identity") {
      const m = t.match(/^(\w[\w\s]+?)\s*:\s*(.+)$/);
      if (m) result.identity[m[1].trim()] = m[2].trim();
    }
    if (section === "activity") {
      const m = t.match(/^(\w[\w\s]+?)\s*:\s*(.+)$/);
      if (m) result.activity[m[1].trim()] = m[2].trim();
    }
    if (section === "volume") {
      const m = t.match(/^([\w\s]+?)\s*:\s*(.+)$/);
      if (m) result.volume[m[1].trim()] = m[2].trim();
    }
    if (section === "balance") {
      const m = t.match(/^──\s*(.+?)\s*:\s*(.+)$/) || t.match(/^(\w[\w\s]+?)\s*:\s*(.+)$/);
      if (m) result.balance[m[1].trim()] = m[2].trim();
    }
    if (section === "counterparties") {
      if (/Top 5 Funders/i.test(t)) { inFunders = true; inRecipients = false; continue; }
      if (/Top 5 Recipients/i.test(t)) { inFunders = false; inRecipients = true; continue; }
      const cpM = t.match(/^(.{1,50})\s{2,}([\d.]+)\s+\w+\s+\((\d+) txs\)$/);
      if (cpM) {
        const entry = { label: cpM[1].trim(), eth: cpM[2], txs: cpM[3] };
        if (inFunders) result.counterparties.funders.push(entry);
        else if (inRecipients) result.counterparties.recipients.push(entry);
      }
    }
    if (section === "flags") {
      // e.g. "🚨 [CRITICAL ] SANCTIONS_HIT" or "🔴 [HIGH    ] MIXER_INTERACTION"
      const flagM = t.match(/[🚨🔴🟡⚠️]\s*\[(\w+)\s*\]\s*(.+)$/);
      if (flagM) {
        result.flags.push({ severity: flagM[1].toLowerCase(), rule: flagM[2].trim(), evidence: "" });
        continue;
      }
      // Evidence line follows (indented)
      if (result.flags.length && !t.startsWith("[") && t.length > 0 && !/^─/.test(t)) {
        result.flags[result.flags.length - 1].evidence += t;
      }
    }
    if (section === "sanctions") {
      if (/No OFAC/.test(t)) result.sanctioned = false;
      if (/SDN match/.test(t)) result.sanctioned = true;
    }
    if (section === "graph") {
      const m = t.match(/^(\w[\w\s]+?)\s*:\s*(.+)$/);
      if (m) result.graphInfo[m[1].trim()] = m[2].trim();
    }
  }

  result.priority = priorityFromFlags(result.flags);
  return result;
}

// NEW: StructuredReport — formatting helpers for investigation_summary.json,
// mirroring wallet_investigator.py's print_report() value formats.
function fmtEth(v, weiValue) {
  return formatEthAmount(v, weiValue);
}
function withUsd(ethStr, usdVal) {
  if (ethStr === null) return null;
  if (usdVal === null || usdVal === undefined) return ethStr;
  return `${ethStr}  (~$${Number(usdVal).toLocaleString(undefined, { maximumFractionDigits: 0 })} USD)`;
}
function fmtDate(iso) {
  if (!iso) return null;
  try {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
  } catch { return iso; }
}

// NEW: StructuredReport — builds the same shape parseLines() produces, but
// from typed JSON fields instead of scraped/regex-matched print() text.
function fromSummaryJson(summary) {
  const token = summary.native_token || "ETH";
  const ident = summary.identity || {};
  const act   = summary.activity  || {};
  const vol   = summary.volume    || {};
  const bs    = summary.balance_sheet || {};
  const cps   = summary.counterparties || {};
  const graph = summary.graph || {};

  const flags = (summary.risk_flags || []).map((f) => ({
    severity: (f.severity || "low").toLowerCase(),
    rule:     f.rule || "",
    evidence: f.evidence || "",
  }));

  const bsField = (key) => {
    const weiKey = {
      current_balance: "current_balance_wei",
      opening_balance_eth: "opening_balance_wei",
    }[key] || `${key}_wei`;
    return formatBalanceSheetAmount(
      bs[key],
      bs[`${key}_usd`],
      token,
      bs[weiKey],
    ) || "Unavailable";
  };

  const result = {
    address:   summary.address || "",
    chain:     summary.chain || "",
    generated: fmtDate(summary.generated_at) || "",
    identity: {
      "Balance":     ident.balance_eth !== undefined && ident.balance_eth !== null
        ? `${fmtEth(ident.balance_eth, ident.balance_wei)} ${token}`
        : ident.balance_status === "unavailable" ? "Unavailable (RPC)" : undefined,
      "Nonce":       ident.nonce !== undefined && ident.nonce !== null ? ident.nonce.toLocaleString() : undefined,
      "Is Contract": ident.is_contract !== undefined && ident.is_contract !== null ? String(ident.is_contract) : undefined,
      "Known Label": ident.label || "Unknown",
      "ENS Name":    ident.ens || "None",
      "Category":    ident.category || "Unknown",
    },
    activity: {
      "First seen":  fmtDate(act.first_seen) || "—",
      "Last seen":   fmtDate(act.last_seen) || "—",
      "Active days": act.active_days !== undefined && act.active_days !== null ? act.active_days.toLocaleString() : "—",
    },
    volume: {
      [`${token} In`]:            withUsd(fmtEth(vol.eth_in, vol.eth_in_wei), vol.eth_in_usd) ?? "Unavailable",
      [`${token} Out`]:           withUsd(fmtEth(vol.eth_out, vol.eth_out_wei), vol.eth_out_usd) ?? "Unavailable",
      [`Internal ${token} In`]:   fmtEth(vol.internal_eth_in, vol.internal_eth_in_wei) ?? "Unavailable",
      [`Internal ${token} Out`]:  fmtEth(vol.internal_eth_out, vol.internal_eth_out_wei) ?? "Unavailable",
      "Total Fees Paid":          vol.total_tx_fees_eth !== undefined && vol.total_tx_fees_eth !== null ? `${fmtEth(vol.total_tx_fees_eth, vol.total_tx_fees_wei)} ${token}` : "Unavailable",
      "Unique Tokens":            vol.unique_tokens !== undefined && vol.unique_tokens !== null ? String(vol.unique_tokens) : undefined,
      "USD Valuation Basis":      vol.usd_valuation_basis,
      "USD Valuation Status":     vol.usd_valuation_status,
      "USD Valuation Times":      vol.usd_valuation_time_range
        ? `${fmtDate(vol.usd_valuation_time_range.first_transaction)}–${fmtDate(vol.usd_valuation_time_range.last_transaction)}`
        : undefined,
    },
    balance: {
      ...balanceSheetStatusFields(bs, ident),
      "Total Received":      bsField("total_received"),
      "Opening Balance":     bsField("opening_balance_eth"),
      "── To Known CEX":     bsField("to_known_cex"),
      "── To Known DeFi":    bsField("to_known_defi"),
      "── To Known Bridge":  bsField("to_known_bridge"),
      "── To Known Mixer":   bsField("to_known_mixer"),
      "── To Known High-Risk": bsField("to_known_high_risk"),
      "── To Unknown Addrs": bsField("to_unknown"),
      "── Fees Paid":        bsField("fees_paid"),
      "── Current Balance":  bsField("current_balance"),
      "Total Outflows":      bsField("total_outflows"),
      "Reconciliation Residual": formatBalanceSheetAmount(
        bs.reconciliation_residual ?? bs.unaccounted,
        bs.reconciliation_residual_usd ?? bs.unaccounted_usd,
        token,
        bs.reconciliation_residual_wei,
      ) || undefined,
      "Known Destination Share": (
        bs.known_destination_share_pct ?? bs.accounted_pct
      ) !== undefined && (bs.known_destination_share_pct ?? bs.accounted_pct) !== null
        ? `${Number(bs.known_destination_share_pct ?? bs.accounted_pct).toFixed(1)}%`
        : "Unavailable",
    },
    flags,
    counterparties: {
      funders:    (cps.funders    || []).map((f) => ({ label: f.label || f.address, eth: fmtEth(f.eth, f.wei) ?? "0.00000", txs: f.txs })),
      recipients: (cps.recipients || []).map((r) => ({ label: r.label || r.address, eth: fmtEth(r.eth, r.wei) ?? "0.00000", txs: r.txs })),
    },
    sanctioned: summary.sanctioned === undefined ? null : summary.sanctioned,
    graphInfo: {
      "Nodes": graph.nodes !== undefined ? String(graph.nodes) : undefined,
      "Edges": graph.edges !== undefined ? String(graph.edges) : undefined,
    },
  };

  result.priority = priorityFromFlags(flags);
  return result;
}

function Card({ title, children, className = "" }) {
  return (
    <div className={`bg-navy-800 border border-navy-600 rounded-lg p-4 ${className}`}>
      <h3 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-3">{title}</h3>
      {children}
    </div>
  );
}

function KV({ label, value, mono = true, className = "" }) {
  if (value === undefined || value === null || value === "") return null;
  return (
    <div className={`flex gap-2 mb-1.5 text-sm ${className}`}>
      <span className="text-slate-500 w-36 shrink-0 text-xs">{label}</span>
      <span className={`text-slate-200 text-xs break-all ${mono ? "font-mono" : ""}`}>{value}</span>
    </div>
  );
}

export default function ScoreCard({
  lines, jobId, streamDone, onPriority, address, chain,
  resultSnapshot = null, showAddToCase = true,
}) {
  // NEW: StructuredReport — structured JSON fetched once the job completes.
  const [summary, setSummary] = useState(null);
  const [summaryTried, setSummaryTried] = useState(false);

  // A new investigation (new jobId) invalidates any previously fetched summary.
  useEffect(() => {
    if (resultSnapshot) return;
    setSummary(null);
    setSummaryTried(false);
  }, [jobId, resultSnapshot]);

  useEffect(() => {
    if (resultSnapshot || !streamDone || !jobId) return;
    let cancelled = false;
    fetchInvestigationSummary({ jobId, address })
      .then((json) => { if (!cancelled) setSummary(json); })
      .finally(() => { if (!cancelled) setSummaryTried(true); });
    return () => { cancelled = true; };
  }, [jobId, streamDone, address, resultSnapshot]);

  // JSON is primary; the regex parse of the live terminal stream is only a
  // last-resort fallback (keeps the card populated while streaming, and
  // covers older runs / a failed Layer-1 summary write).
  const effectiveSummary = resultSnapshot || summary;
  const jsonData  = effectiveSummary ? fromSummaryJson(effectiveSummary) : null;
  const regexData = (!jsonData && lines && lines.length > 0) ? parseLines(lines) : null;
  const data = jsonData || regexData;

  const hasContent =
    !!data && (data.address || Object.keys(data.identity).length > 0 || data.flags.length > 0);

  // Notify parent of computed priority so history entries can be updated
  useEffect(() => {
    if (data?.priority && onPriority) {
      onPriority(data.priority);
    }
  }, [data?.priority]);

  if (!hasContent) {
    // Job finished, we tried the structured fetch, and there's nothing to
    // show from either source — a clear state instead of silently nothing.
    if ((streamDone || resultSnapshot) && (summaryTried || resultSnapshot)) {
      return (
        <div className="mt-4 rounded-lg border border-navy-600 bg-navy-800 px-4 py-3 text-xs text-slate-400">
          Investigation summary unavailable.
        </div>
      );
    }
    return null;
  }

  const priCls = priorityColor(data.priority);

  return (
    <div className="space-y-4 mt-4">
      {/* Priority banner */}
      <div className={`border rounded-lg px-5 py-3 flex items-center justify-between ${priCls}`}>
        <div>
          <div className="text-xs text-slate-400">Risk Assessment</div>
          <div className="text-2xl font-bold">{data.priority}</div>
        </div>
        {effectiveSummary && showAddToCase && (
          <AddToActiveCaseButton
            artifactType="investigation_result"
            refId={jobId}
            payload={{
              ...effectiveSummary,
              address: effectiveSummary.address || address,
              chain: effectiveSummary.chain || chain,
            }}
          />
        )}
        <div className="text-right text-xs text-slate-400">
          <div>{data.flags.length} risk flag{data.flags.length !== 1 ? "s" : ""}</div>
          {data.flags.filter((f) => f.severity === "critical" || f.severity === "high").length > 0 && (
            <div className="text-red-400">
              {data.flags.filter((f) => f.severity === "critical" || f.severity === "high").length} high/critical
            </div>
          )}
        </div>
      </div>

      {/* Balance Sheet — most analytically useful; shown first, full width */}
      {Object.keys(data.balance).length > 0 && (
        <Card title="Balance Sheet">
          <div className="grid grid-cols-2 gap-x-8">
            {Object.entries(data.balance).map(([k, v]) => (
              <KV key={k} label={k} value={v} />
            ))}
          </div>
        </Card>
      )}

      <div className="grid grid-cols-2 gap-4">
        {/* Identity */}
        {Object.keys(data.identity).length > 0 && (
          <Card title="Identity">
            {Object.entries(data.identity).map(([k, v]) => (
              <KV key={k} label={k} value={v} />
            ))}
            {Object.keys(data.activity).length > 0 && (
              <>
                <div className="border-t border-navy-600 my-2" />
                {Object.entries(data.activity).map(([k, v]) => (
                  <KV key={k} label={k} value={v} mono={false} />
                ))}
              </>
            )}
          </Card>
        )}

        {/* Volume */}
        {Object.keys(data.volume).length > 0 && (
          <Card title="Volume">
            {Object.entries(data.volume).map(([k, v]) => (
              <KV key={k} label={k} value={v} />
            ))}
          </Card>
        )}
      </div>

      {/* Counterparties */}
      {(data.counterparties.funders.length > 0 || data.counterparties.recipients.length > 0) && (
        <div className="grid grid-cols-2 gap-4">
          <Card title="Top Funders">
            {data.counterparties.funders.length === 0
              ? <p className="text-xs text-slate-500">None</p>
              : data.counterparties.funders.map((f, i) => (
                  <div key={i} className="flex justify-between text-xs mb-1.5">
                    <span className="text-slate-300 font-mono truncate mr-2">{f.label}</span>
                    <span className="text-cyan-400 shrink-0">{f.eth} ETH</span>
                  </div>
                ))}
          </Card>
          <Card title="Top Recipients">
            {data.counterparties.recipients.length === 0
              ? <p className="text-xs text-slate-500">None</p>
              : data.counterparties.recipients.map((r, i) => (
                  <div key={i} className="flex justify-between text-xs mb-1.5">
                    <span className="text-slate-300 font-mono truncate mr-2">{r.label}</span>
                    <span className="text-orange-400 shrink-0">{r.eth} ETH</span>
                  </div>
                ))}
          </Card>
        </div>
      )}

      {/* Risk Flags */}
      {data.flags.length > 0 && (
        <Card title="Risk Flags">
          <div className="space-y-2">
            {data.flags.map((f, i) => (
              <div key={i} className="flex gap-3 items-start">
                <span className={`text-xs px-2 py-0.5 rounded font-bold shrink-0 ${severityColor(f.severity)}`}>
                  {f.severity.toUpperCase()}
                </span>
                <div>
                  <div className="text-sm text-slate-200 font-mono">{f.rule}</div>
                  {f.evidence && <div className="text-xs text-slate-400 mt-0.5">{f.evidence}</div>}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Sanctions */}
      {data.sanctioned !== null && (
        <div className={`rounded-lg border px-4 py-3 text-sm flex items-center gap-2 ${data.sanctioned ? "border-red-600 bg-red-950/40 text-red-300" : "border-green-800 bg-green-950/20 text-green-400"}`}>
          {data.sanctioned ? <ShieldSlashIcon size={14} /> : <ShieldCheckIcon size={14} />}
          {data.sanctioned ? "OFAC SDN match detected" : "No OFAC SDN hits"}
        </div>
      )}
    </div>
  );
}
