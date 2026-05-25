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
 * Clicking copies `address` to clipboard. Shows "Copied!" tooltip for 1.5s.
 */
export default function CopyAddress({ address, children }) {
  const [hovered, setHovered] = useState(false);
  const [copied, setCopied] = useState(false);

  function handleCopy(e) {
    e.stopPropagation();
    if (!address) return;

    // FIX: Support environments where navigator.clipboard is unavailable
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(address).then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      }).catch(() => {
        // Fallback to execCommand if Clipboard API fails
        fallbackCopy(address);
      });
    } else {
      // Fallback for environments without Clipboard API
      fallbackCopy(address);
    }
  }

  function fallbackCopy(text) {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    try {
      textarea.select();
      document.execCommand('copy');
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch (err) {
      console.error('Copy failed:', err);
    } finally {
      document.body.removeChild(textarea);
    }
  }

  return (
    <span
      className="inline-flex items-center gap-1 relative"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {children}
      {hovered && (
        <button
          onClick={handleCopy}
          title="Copy address"
          className="text-slate-500 hover:text-slate-200 transition-colors shrink-0 relative"
          tabIndex={-1}
        >
          {copied ? (
            <>
              <span className="text-green-400 text-xs leading-none">✓</span>
              {/* FIX AREA 2: Show "Copied!" tooltip below the checkmark */}
              <span className="absolute top-full left-1/2 -translate-x-1/2 mt-1 px-2 py-0.5 bg-green-900/90 text-green-300 text-xs rounded whitespace-nowrap pointer-events-none">
                Copied!
              </span>
            </>
          ) : (
            <ClipIcon />
          )}
        </button>
      )}
    </span>
  );
}
