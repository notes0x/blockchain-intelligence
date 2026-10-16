import { useState } from "react";
import CopyAddress from "./CopyAddress.jsx";
import TokenBadge from "./TokenBadge.jsx";
import LabelButton from "./LabelButton.jsx";
import { ChevronDownIcon, ChevronUpIcon, LinkIcon } from "./Icons.jsx";
import AddToActiveCaseButton from "./AddToActiveCaseButton.jsx";

export function alertColor(alertType) {
  switch (alertType) {
    case "KNOWN_ADDRESS_TRANSACTION":
      return {
        borderClass: "alert-border-red",
        bg:    "rgba(229, 57, 53, 0.05)",
        badge: "bg-red-700 text-red-100",
        dot:   "var(--accent-red)",
      };
    case "FAN_IN_DETECTED":
      return {
        borderClass: "alert-border-amber",
        bg:    "rgba(232, 152, 32, 0.05)",
        badge: "bg-blue-700 text-blue-100",
        dot:   "var(--accent-amber)",
      };
    case "VELOCITY_ALERT":
      return {
        borderClass: "alert-border-green",
        bg:    "rgba(16, 185, 129, 0.04)",
        badge: "bg-lime-700 text-lime-100",
        dot:   "var(--accent-green)",
      };
    default: // SPOOF_TOKEN_SENDER, SPOOF_CONTRACT_DEPLOYED
      return {
        borderClass: "alert-border-purple",
        bg:    "rgba(139, 92, 246, 0.05)",
        badge: "bg-purple-700 text-purple-100",
        dot:   "var(--accent-purple)",
      };
  }
}

function FieldRow({ label, value, mono = true }) {
  if (!value && value !== 0) return null;
  return (
    <div style={{ display: "flex", gap: "8px", marginBottom: "4px" }}>
      <span style={{
        fontFamily: "var(--font-mono)",
        fontSize:   "0.60rem",
        color:      "var(--text-secondary)",
        width:      "110px",
        flexShrink: 0,
        letterSpacing: "0.04em",
      }}>
        {label}
      </span>
      <span style={{
        fontFamily: mono ? "var(--font-mono)" : "var(--font-ui)",
        fontSize:   "var(--text-xs)",
        color:      "var(--text-secondary)",
        wordBreak:  "break-all",
        lineHeight: 1.5,
      }}>
        {value}
      </span>
    </div>
  );
}

export default function AlertCard({ alert, onInvestigate, onLabelAddress, addressCount }) {
  const [showNotes, setShowNotes] = useState(false);
  const c    = alertColor(alert.alert_type);
  const type = alert.alert_type;

  return (
    <div
      className={c.borderClass}
      style={{
        background:   c.bg,
        border:       "1px solid var(--border-normal)",
        borderRadius: "2px",
        padding:      "12px 14px",
        marginBottom: "8px",
        transition:   "background 0.15s",
      }}
      onMouseEnter={(e) => { e.currentTarget.style.background = c.bg.replace("0.05", "0.08").replace("0.04", "0.07"); }}
      onMouseLeave={(e) => { e.currentTarget.style.background = c.bg; }}
    >
      {/* Header */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "10px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: c.dot, flexShrink: 0, boxShadow: `0 0 5px ${c.dot}` }} />
          <span className={`text-xs px-2 py-0.5 rounded font-mono font-bold ${c.badge}`} style={{ borderRadius: "2px", fontSize: "0.65rem", letterSpacing: "0.06em" }}>
            {type.replace(/_/g, " ")}
          </span>
          <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.04em" }}>
            {alert.alert_id}
          </span>
        </div>
        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)", flexShrink: 0 }}>
          {alert.timestamp_utc}
        </span>
      </div>

      {/* Matched address */}
      <div style={{ marginBottom: "10px", display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
        <CopyAddress address={alert.matched_address}>
          <button
            onClick={() => onInvestigate?.(alert.matched_address, alert.chain)}
            style={{
              fontFamily: "var(--font-mono)",
              fontSize:   "var(--text-sm)",
              color:      "var(--accent-cyan)",
              background: "none",
              border:     "none",
              cursor:     "pointer",
              padding:    0,
              textAlign:  "left",
              wordBreak:  "break-all",
              lineHeight: 1.4,
            }}
            title="Open in Investigate tab"
          >
            {alert.matched_address}
          </button>
        </CopyAddress>
        {alert.address_label && alert.address_label !== "Unknown" && (
          <span style={{
            fontFamily:  "var(--font-mono)",
            fontSize:    "var(--text-xs)",
            color:       "var(--accent-amber)",
            background:  "rgba(232,152,32,0.08)",
            border:      "1px solid rgba(232,152,32,0.25)",
            borderRadius: "2px",
            padding:     "1px 6px",
          }}>
            [{alert.address_label}]
          </span>
        )}
        {addressCount > 1 && (
          <span style={{
            color:       "var(--accent-amber)",
            fontSize:    "0.7rem",
            marginLeft:  "4px",
            fontFamily:  "var(--font-mono)",
          }}>
            ×{addressCount}
          </span>
        )}
        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.58rem", color: "var(--text-dim)" }}>
          {alert.chain || "chain unavailable (legacy alert)"}
        </span>
        <LabelButton address={alert.matched_address} onLabelAddress={onLabelAddress} style={{ marginLeft: "auto" }} />
        <AddToActiveCaseButton
          artifactType="monitor_alert"
          refId={alert.alert_id}
          payload={{ ...alert, address: alert.matched_address, chain: alert.chain }}
        />
      </div>

      {/* Type-specific fields */}
      <div>
        {type === "FAN_IN_DETECTED" && <>
          <FieldRow label="UNIQUE SENDERS" value={alert.unique_sender_count} />
          <FieldRow label="TOTAL ETH RECV" value={alert.total_eth_received ? `${parseFloat(alert.total_eth_received).toFixed(5)} ETH` : null} />
          <FieldRow label="WINDOW"         value={alert.window_minutes ? `${alert.window_minutes} min` : null} />
          {alert.senders && <FieldRow label="SENDERS" value={alert.senders.slice(0, 120) + (alert.senders.length > 120 ? "…" : "")} />}
        </>}

        {type === "VELOCITY_ALERT" && <>
          <FieldRow label="ETH RECV (WIN)"  value={alert.eth_received_window ? `${parseFloat(alert.eth_received_window).toFixed(5)} ETH` : null} />
          <FieldRow label="TX IN WINDOW"    value={alert.tx_count_in_window} />
          <FieldRow label="WINDOW"          value={alert.velocity_window_minutes ? `${alert.velocity_window_minutes} min` : null} />
          {alert.velocity_signals && <FieldRow label="SIGNALS" value={alert.velocity_signals} />}
        </>}

        {type === "KNOWN_ADDRESS_TRANSACTION" && <>
          <FieldRow label="COUNTERPARTY"   value={alert.counterparty_address ? `${alert.counterparty_address.slice(0, 12)}…${alert.counterparty_address.slice(-4)}` : null} />
          <FieldRow label="LABEL"          value={alert.counterparty_label} mono={false} />
          <FieldRow label="VALUE"          value={alert.value_eth ? `${parseFloat(alert.value_eth).toFixed(5)} ETH` : null} />
          <FieldRow label="DIRECTION"      value={alert.direction} />
          {alert.token_symbol && (
            <div style={{ display: "flex", alignItems: "center", gap: "8px", marginTop: "4px" }}>
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-dim)", width: "110px" }}>TOKEN</span>
              <TokenBadge symbol={alert.token_symbol} />
            </div>
          )}
        </>}

        {(type === "SPOOF_TOKEN_SENDER" || type === "SPOOF_CONTRACT_DEPLOYED") && <>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "4px" }}>
            <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.60rem", color: "var(--text-secondary)", width: "110px" }}>TOKEN SYMBOL</span>
            {alert.token_symbol ? <TokenBadge symbol={alert.token_symbol} /> : <span style={{ fontFamily: "var(--font-mono)", fontSize: "var(--text-xs)", color: "var(--text-secondary)" }}>—</span>}
          </div>
          <FieldRow label="SPOOF REASON"  value={alert.spoof_reason} mono={false} />
          <FieldRow label="RESEMBLES"     value={alert.resembles} />
          <FieldRow label="CREATOR"       value={alert.token_creator ? `${alert.token_creator.slice(0, 12)}…${alert.token_creator.slice(-4)}` : null} />
        </>}

        <FieldRow label="BLOCK" value={alert.block_number} />

        {/* Notes — collapsible */}
        {alert.notes && (
          <div style={{ marginTop: "4px" }}>
            <button
              onClick={() => setShowNotes((v) => !v)}
              style={{
                display:       "flex",
                alignItems:    "center",
                gap:           "4px",
                fontFamily:    "var(--font-mono)",
                fontSize:      "0.60rem",
                letterSpacing: "0.06em",
                color:         "var(--accent-blue)",
                background:    "none",
                border:        "none",
                cursor:        "pointer",
                padding:       0,
              }}
              onMouseEnter={(e) => { e.currentTarget.style.textDecoration = "underline"; e.currentTarget.style.filter = "brightness(1.2)"; }}
              onMouseLeave={(e) => { e.currentTarget.style.textDecoration = "none"; e.currentTarget.style.filter = ""; }}
            >
              {showNotes ? <ChevronDownIcon size={10} /> : <ChevronUpIcon size={10} />}
              {showNotes ? "HIDE DETAILS" : "SHOW DETAILS"}
            </button>
            {showNotes && (
              <div style={{
                marginTop:    "6px",
                fontFamily:   "var(--font-mono)",
                fontSize:     "var(--text-xs)",
                color:        "var(--text-secondary)",
                wordBreak:    "break-all",
                background:   "var(--bg-elevated)",
                border:       "1px solid var(--border-dim)",
                borderRadius: "2px",
                padding:      "6px 8px",
                lineHeight:   1.6,
              }}>
                {alert.notes}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Footer */}
      {alert.explorer_url && (
        <div style={{
          marginTop:  "10px",
          paddingTop: "10px",
          borderTop:  "1px solid var(--border-dim)",
          display:    "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}>
          <a
            href={alert.explorer_url}
            target="_blank"
            rel="noopener noreferrer"
            style={{
              display:    "flex",
              alignItems: "center",
              gap:        "4px",
              fontFamily: "var(--font-mono)",
              fontSize:   "var(--text-xs)",
              color:      "var(--accent-blue)",
              textDecoration: "none",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.color = "#64a6e0"; e.currentTarget.style.textDecoration = "underline"; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = "var(--accent-blue)"; e.currentTarget.style.textDecoration = "none"; }}
          >
            <LinkIcon size={11} />
            Etherscan
          </a>
          <button
            onClick={() => onInvestigate?.(alert.matched_address, alert.chain)}
            style={{
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              letterSpacing: "0.06em",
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
            INVESTIGATE →
          </button>
        </div>
      )}
    </div>
  );
}
