/**
 * ScoreCard — parses wallet_investigator.py terminal output lines into
 * structured sections (identity, volume, balance sheet, risk flags).
 * All parsing is regex-based on the known print_report() format.
 */
import { useEffect } from "react";
import { ShieldCheckIcon, ShieldSlashIcon } from "./Icons.jsx";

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

export default function ScoreCard({ lines, jobId, onPriority }) {
  if (!lines || lines.length === 0) return null;
  const data = parseLines(lines);

  const hasContent =
    data.address || Object.keys(data.identity).length > 0 || data.flags.length > 0;
  if (!hasContent) return null;

  // Notify parent of computed priority so history entries can be updated
  useEffect(() => {
    if (data.priority && onPriority) {
      onPriority(data.priority);
    }
  }, [data.priority]);

  const priCls = priorityColor(data.priority);

  return (
    <div className="space-y-4 mt-4">
      {/* Priority banner */}
      <div className={`border rounded-lg px-5 py-3 flex items-center justify-between ${priCls}`}>
        <div>
          <div className="text-xs text-slate-400">Risk Assessment</div>
          <div className="text-2xl font-bold">{data.priority}</div>
        </div>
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
