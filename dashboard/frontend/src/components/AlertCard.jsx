import { useState } from "react";
import CopyAddress from "./CopyAddress.jsx";
import { ChevronDownIcon, ChevronUpIcon, LinkIcon } from "./Icons.jsx";

export function alertColor(alertType) {
  switch (alertType) {
    case "KNOWN_ADDRESS_TRANSACTION": return {
      border: "border-red-700", bg: "bg-red-950/30", badge: "bg-red-700 text-red-100",
      glow: "shadow-red-900/40", dot: "bg-red-400",
    };
    case "FAN_IN_DETECTED": return {
      border: "border-blue-700", bg: "bg-blue-950/30", badge: "bg-blue-700 text-blue-100",
      glow: "shadow-blue-900/40", dot: "bg-blue-400",
    };
    case "VELOCITY_ALERT": return {
      border: "border-lime-700", bg: "bg-lime-950/20", badge: "bg-lime-700 text-lime-100",
      glow: "shadow-lime-900/40", dot: "bg-lime-400",
    };
    default: // SPOOF_TOKEN_SENDER, SPOOF_CONTRACT_DEPLOYED
      return {
        border: "border-purple-700", bg: "bg-purple-950/30", badge: "bg-purple-700 text-purple-100",
        glow: "shadow-purple-900/40", dot: "bg-purple-400",
      };
  }
}

function truncAddr(addr, len = 8) {
  if (!addr || addr.length < 16) return addr;
  return `${addr.slice(0, len)}…${addr.slice(-4)}`;
}

function FieldRow({ label, value, mono = true }) {
  if (!value && value !== 0) return null;
  return (
    <div className="flex gap-2 text-xs">
      <span className="text-slate-500 w-28 shrink-0">{label}</span>
      <span className={`text-slate-300 break-all ${mono ? "font-mono" : ""}`}>{value}</span>
    </div>
  );
}

export default function AlertCard({ alert, onInvestigate }) {
  const [showNotes, setShowNotes] = useState(false);
  const c = alertColor(alert.alert_type);
  const type = alert.alert_type;

  return (
    <div
      className={`
        rounded-lg border p-4 mb-3 transition-all shadow-lg
        ${c.border} ${c.bg} hover:shadow-xl cursor-default
      `}
    >
      {/* Header row */}
      <div className="flex items-start justify-between gap-4 mb-3">
        <div className="flex items-center gap-2">
          <span className={`inline-block w-2 h-2 rounded-full ${c.dot}`} />
          <span className={`text-xs px-2 py-0.5 rounded font-mono font-bold ${c.badge}`}>
            {type}
          </span>
          <span className="text-xs text-slate-500 font-mono">{alert.alert_id}</span>
        </div>
        <span className="text-xs text-slate-500 shrink-0">{alert.timestamp_utc}</span>
      </div>

      {/* Matched address — clickable */}
      <div className="mb-3">
        <CopyAddress address={alert.matched_address}>
          <button
            onClick={() => onInvestigate?.(alert.matched_address)}
            className="font-mono text-sm text-cyan-400 hover:text-cyan-300 hover:underline break-all text-left"
            title="Open in Investigate tab"
          >
            {alert.matched_address}
          </button>
        </CopyAddress>
        {alert.address_label && alert.address_label !== "Unknown" && (
          <span className="ml-2 text-xs text-yellow-400 font-mono">[{alert.address_label}]</span>
        )}
      </div>

      {/* Type-specific fields */}
      <div className="space-y-1">
        {(type === "FAN_IN_DETECTED") && <>
          <FieldRow label="Unique senders" value={alert.unique_sender_count} />
          <FieldRow label="Total ETH recv" value={alert.total_eth_received ? `${parseFloat(alert.total_eth_received).toFixed(5)} ETH` : null} />
          <FieldRow label="Window" value={alert.window_minutes ? `${alert.window_minutes} min` : null} />
          {alert.senders && <FieldRow label="Senders" value={alert.senders.slice(0, 120) + (alert.senders.length > 120 ? "…" : "")} />}
        </>}

        {(type === "VELOCITY_ALERT") && <>
          <FieldRow label="ETH recv (window)" value={alert.eth_received_window ? `${parseFloat(alert.eth_received_window).toFixed(5)} ETH` : null} />
          <FieldRow label="Tx in window" value={alert.tx_count_in_window} />
          <FieldRow label="Window" value={alert.velocity_window_minutes ? `${alert.velocity_window_minutes} min` : null} />
          {alert.velocity_signals && <FieldRow label="Signals" value={alert.velocity_signals} />}
        </>}

        {(type === "KNOWN_ADDRESS_TRANSACTION") && <>
          <FieldRow label="Counterparty" value={alert.counterparty_address ? truncAddr(alert.counterparty_address, 12) : null} />
          <FieldRow label="Label" value={alert.counterparty_label} mono={false} />
          <FieldRow label="Value" value={alert.value_eth ? `${parseFloat(alert.value_eth).toFixed(5)} ETH` : null} />
          <FieldRow label="Direction" value={alert.direction} />
        </>}

        {(type === "SPOOF_TOKEN_SENDER" || type === "SPOOF_CONTRACT_DEPLOYED") && <>
          <FieldRow label="Token symbol" value={alert.token_symbol} />
          <FieldRow label="Spoof reason" value={alert.spoof_reason} mono={false} />
          <FieldRow label="Resembles" value={alert.resembles} />
          <FieldRow label="Creator" value={alert.token_creator ? truncAddr(alert.token_creator, 12) : null} />
        </>}

        {/* Block */}
        <FieldRow label="Block" value={alert.block_number} />
        {/* Notes — collapsed by default; contains raw debug fields */}
        {alert.notes && (
          <div className="mt-1">
            <button
              onClick={() => setShowNotes((v) => !v)}
              className="text-xs text-slate-600 hover:text-slate-400 select-none flex items-center gap-1"
            >
              {showNotes ? <ChevronDownIcon size={12} /> : <ChevronUpIcon size={12} />}
              {showNotes ? "Hide details" : "Show details"}
            </button>
            {showNotes && (
              <div className="mt-1.5 text-xs text-slate-400 font-mono break-all bg-navy-900/60 rounded px-2 py-1.5">
                {alert.notes}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Footer: explorer link */}
      {alert.explorer_url && (
        <div className="mt-3 pt-3 border-t border-white/5 flex justify-between items-center">
          <a
            href={alert.explorer_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-slate-500 hover:text-slate-300 font-mono flex items-center gap-1"
          >
            <LinkIcon size={12} />
            Etherscan
          </a>
          <button
            onClick={() => onInvestigate?.(alert.matched_address)}
            className="text-xs px-3 py-1 rounded bg-slate-700 hover:bg-slate-600 text-slate-300"
          >
            Open in Investigate →
          </button>
        </div>
      )}
    </div>
  );
}
