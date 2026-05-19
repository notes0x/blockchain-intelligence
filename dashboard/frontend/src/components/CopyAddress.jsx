import { useState } from "react";

function ClipIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.5">
      <rect x="4" y="1" width="7" height="9" rx="1" />
      <path d="M2 3.5V10a1 1 0 001 1h5" />
    </svg>
  );
}

/**
 * CopyAddress — wraps children in a flex span with hover tracking.
 * On hover, shows a small clipboard button to the right of children.
 * Clicking copies `address` to clipboard. Shows "✓" for 1.5s.
 */
export default function CopyAddress({ address, children }) {
  const [hovered, setHovered] = useState(false);
  const [copied, setCopied] = useState(false);

  function handleCopy(e) {
    e.stopPropagation();
    if (!address) return;
    navigator.clipboard.writeText(address).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }).catch(() => {});
  }

  return (
    <span
      className="inline-flex items-center gap-1"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {children}
      {hovered && (
        <button
          onClick={handleCopy}
          title="Copy address"
          className="text-slate-500 hover:text-slate-200 transition-colors shrink-0"
          tabIndex={-1}
        >
          {copied ? (
            <span className="text-green-400 text-xs leading-none">✓</span>
          ) : (
            <ClipIcon />
          )}
        </button>
      )}
    </span>
  );
}
