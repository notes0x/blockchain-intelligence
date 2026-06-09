import { useState } from "react";

function truncateMono(address) {
  if (!address || address.length < 16) return address;
  return `${address.slice(0, 8)}·····${address.slice(-6)}`;
}

function fallbackCopy(text, onDone) {
  const el = document.createElement("textarea");
  el.value = text;
  el.style.position = "fixed";
  el.style.opacity = "0";
  document.body.appendChild(el);
  try {
    el.select();
    document.execCommand("copy");
    onDone();
  } catch {}
  finally { document.body.removeChild(el); }
}

/**
 * CopyAddress — enforces monospace middle-dot truncation on addresses.
 * Hover to reveal full address in tooltip; icon appears on hover only.
 * On copy: brief "Copied" flash for 1.5 s.
 *
 * Props:
 *   address  — the full 0x… address string
 *   children — optional override content (renders instead of truncated address)
 *   showFull — if true, show full address text (no truncation) but still copy-able
 */
export default function CopyAddress({ address, children, showFull = false }) {
  const [hovered, setCopied_h] = useState(false);
  const [copied, setCopied]   = useState(false);

  function handleCopy(e) {
    e.stopPropagation();
    if (!address) return;
    const done = () => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    };
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(address).then(done).catch(() => fallbackCopy(address, done));
    } else {
      fallbackCopy(address, done);
    }
  }

  const displayText = copied
    ? "Copied"
    : showFull
      ? address
      : truncateMono(address);

  return (
    <span
      className="inline-flex items-center gap-1 relative group"
      onMouseEnter={() => setCopied_h(true)}
      onMouseLeave={() => setCopied_h(false)}
      title={address}
    >
      {children ? (
        <>
          {children}
          {hovered && (
            <button
              onClick={handleCopy}
              tabIndex={-1}
              style={{
                color:      copied ? "var(--accent-green)" : "var(--text-dim)",
                background: "none",
                border:     "none",
                cursor:     "pointer",
                padding:    0,
                flexShrink: 0,
                transition: "color 0.12s",
              }}
              title="Copy address"
            >
              {copied ? (
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.65rem" }}>✓</span>
              ) : (
                <ClipIcon />
              )}
            </button>
          )}
        </>
      ) : (
        <button
          onClick={handleCopy}
          style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "var(--text-xs)",
            letterSpacing: "0.02em",
            color:         copied ? "var(--accent-green)" : "var(--accent-cyan)",
            background:    "none",
            border:        "none",
            cursor:        "pointer",
            padding:       0,
            transition:    "color 0.12s",
          }}
          title={address}
        >
          {displayText}
        </button>
      )}

      {/* Full-address tooltip on hover (only shown when children present and not in copied state) */}
      {children && hovered && !copied && address && (
        <span
          style={{
            position:      "absolute",
            bottom:        "100%",
            left:          0,
            marginBottom:  "4px",
            background:    "var(--bg-elevated)",
            border:        "1px solid var(--border-bright)",
            borderRadius:  "2px",
            padding:       "3px 8px",
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.65rem",
            letterSpacing: "0.02em",
            color:         "var(--accent-cyan)",
            whiteSpace:    "nowrap",
            pointerEvents: "none",
            zIndex:        50,
          }}
        >
          {address}
        </span>
      )}
    </span>
  );
}

function ClipIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <rect x="4" y="1" width="7" height="9" rx="1" />
      <path d="M2 3.5V10a1 1 0 001 1h5" />
    </svg>
  );
}
