import { useState, useEffect, useCallback } from "react";
import { XIcon } from "./Icons.jsx";

// ── Dropdown options (order matches the analyst's mental model) ──
// "other" is a UI affordance only — selecting it reveals a free-text field and
// the typed slug is sent as the category. Keep in sync with LABEL_CATEGORIES
// in dashboard/app.py (address_type is a plain VARCHAR(50), no DB enum).
const CATEGORY_OPTIONS = [
  "unknown", "exchange_cex", "exchange_dex", "defi_protocol", "bridge",
  "mixer", "treasury", "smart_contract", "miner", "nft_marketplace",
  "gambling", "high_risk", "sanctioned", "scammer", "hacker",
  "cex_deposit", "personal_wallet", "other",
];

// Mirror of app.py _CUSTOM_CATEGORY_RE so we validate before the round-trip.
const CUSTOM_CATEGORY_RE = /^[a-z][a-z0-9_]{0,49}$/;

const SOURCE_OPTIONS = [
  "lookonchain", "investigator", "arkham", "etherscan", "dune", "inferred",
];

const labelStyle = {
  fontFamily:    "var(--font-mono)",
  fontSize:      "0.60rem",
  letterSpacing: "0.1em",
  color:         "var(--text-secondary)",
  textTransform: "uppercase",
  display:       "block",
  marginBottom:  "5px",
};

const inputBase = {
  width:        "100%",
  background:   "var(--bg-input)",
  border:       "1px solid var(--border-normal)",
  color:        "var(--text-primary)",
  fontFamily:   "var(--font-mono)",
  fontSize:     "var(--text-xs)",
  borderRadius: "2px",
  padding:      "7px 10px",
  outline:      "none",
  boxSizing:    "border-box",
  transition:   "border-color 0.12s",
};

export default function LabelModal({ address: initialAddress, chain = "ethereum", onSave, onClose }) {
  const [address,    setAddress]    = useState(initialAddress || "");
  const [label,      setLabel]      = useState("");
  const [category,   setCategory]   = useState("unknown");
  const [customCategory, setCustomCategory] = useState("");
  const [source,     setSource]     = useState("lookonchain");
  const [sourceUrl,  setSourceUrl]  = useState("");
  const [confidence, setConfidence] = useState(0.75);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error,        setError]        = useState(null);
  const [success,      setSuccess]      = useState(false);

  // Close on Escape
  const handleClose = useCallback(() => { onClose?.(); }, [onClose]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") handleClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [handleClose]);

  async function handleSave() {
    const addr = address.trim();
    if (!addr.startsWith("0x") || addr.length !== 42) {
      setError("Address must start with 0x and be 42 characters.");
      return;
    }
    if (!label.trim()) {
      setError("Label is required.");
      return;
    }

    // Resolve the category: when "other" is picked, send the typed slug.
    let effectiveCategory = category;
    if (category === "other") {
      effectiveCategory = customCategory.trim().toLowerCase();
      if (!effectiveCategory) {
        setError("Enter a custom category.");
        return;
      }
      if (!CUSTOM_CATEGORY_RE.test(effectiveCategory)) {
        setError("Custom category must start with a letter and use only lowercase letters, digits, or underscores (max 50).");
        return;
      }
    }

    setError(null);
    setIsSubmitting(true);
    try {
      const res = await fetch("/api/addresses/label", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          address:    addr,
          chain,
          label:      label.trim(),
          category:   effectiveCategory,
          source,
          source_url: sourceUrl.trim() || undefined,
          confidence,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      setSuccess(true);
      setTimeout(() => { onSave?.(data); }, 1500);
    } catch (e) {
      setError(e.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div
      onClick={handleClose}
      style={{
        position:       "fixed",
        inset:          0,
        background:     "rgba(0,0,0,0.6)",
        display:        "flex",
        alignItems:     "center",
        justifyContent: "center",
        zIndex:         1000,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width:        "460px",
          maxWidth:     "92vw",
          background:   "var(--bg-card)",
          border:       "1px solid var(--border-normal)",
          borderRadius: "4px",
          boxShadow:    "0 12px 40px rgba(0,0,0,0.5)",
          fontFamily:   "var(--font-ui)",
        }}
      >
        {/* Header */}
        <div style={{
          display:        "flex",
          alignItems:     "center",
          justifyContent: "space-between",
          padding:        "12px 16px",
          borderBottom:   "1px solid var(--border-normal)",
        }}>
          <span style={{
            fontFamily:    "var(--font-mono)",
            fontSize:      "0.72rem",
            letterSpacing: "0.12em",
            fontWeight:    700,
            color:         "var(--text-primary)",
          }}>
            LABEL ADDRESS
          </span>
          <button
            onClick={handleClose}
            style={{
              background: "none",
              border:     "none",
              color:      "var(--text-dim)",
              cursor:     "pointer",
              display:    "flex",
              alignItems: "center",
              padding:    "2px",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.color = "var(--text-primary)"; }}
            onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-dim)"; }}
            title="Close (Esc)"
          >
            <XIcon size={14} />
          </button>
        </div>

        {/* Body */}
        <div style={{ padding: "16px", display: "flex", flexDirection: "column", gap: "14px" }}>
          {/* Address */}
          <div>
            <label style={labelStyle}>Address</label>
            <input
              type="text"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="0x…"
              style={{ ...inputBase, fontFamily: "var(--font-mono)" }}
              onFocus={(e) => { e.target.style.borderColor = "var(--border-bright)"; }}
              onBlur={(e)  => { e.target.style.borderColor = "var(--border-normal)"; }}
            />
          </div>

          {/* Label */}
          <div>
            <label style={labelStyle}>Label</label>
            <input
              type="text"
              value={label}
              maxLength={200}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="e.g. Jump Trading"
              style={inputBase}
              onFocus={(e) => { e.target.style.borderColor = "var(--border-bright)"; }}
              onBlur={(e)  => { e.target.style.borderColor = "var(--border-normal)"; }}
            />
          </div>

          {/* Category + Source */}
          <div style={{ display: "flex", gap: "12px" }}>
            <div style={{ flex: 1 }}>
              <label style={labelStyle}>Category</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                style={{ ...inputBase, cursor: "pointer" }}
              >
                {CATEGORY_OPTIONS.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              {category === "other" && (
                <input
                  type="text"
                  value={customCategory}
                  maxLength={50}
                  onChange={(e) => setCustomCategory(e.target.value)}
                  placeholder="custom_category"
                  style={{ ...inputBase, fontFamily: "var(--font-mono)", marginTop: "8px" }}
                  onFocus={(e) => { e.target.style.borderColor = "var(--border-bright)"; }}
                  onBlur={(e)  => { e.target.style.borderColor = "var(--border-normal)"; }}
                />
              )}
            </div>
            <div style={{ flex: 1 }}>
              <label style={labelStyle}>Source</label>
              <select
                value={source}
                onChange={(e) => setSource(e.target.value)}
                style={{ ...inputBase, cursor: "pointer" }}
              >
                {SOURCE_OPTIONS.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>
          </div>

          {/* Source URL */}
          <div>
            <label style={labelStyle}>Source URL (optional)</label>
            <input
              type="text"
              value={sourceUrl}
              onChange={(e) => setSourceUrl(e.target.value)}
              placeholder="https://x.com/lookonchain/status/…"
              style={{ ...inputBase, fontFamily: "var(--font-mono)" }}
              onFocus={(e) => { e.target.style.borderColor = "var(--border-bright)"; }}
              onBlur={(e)  => { e.target.style.borderColor = "var(--border-normal)"; }}
            />
          </div>

          {/* Confidence slider */}
          <div>
            <label style={labelStyle}>
              Confidence: <span style={{ color: "var(--accent-amber)" }}>{confidence.toFixed(2)}</span>
            </label>
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.6rem", color: "var(--text-dim)" }}>0.5</span>
              <input
                type="range"
                min={0.5}
                max={1.0}
                step={0.05}
                value={confidence}
                onChange={(e) => setConfidence(parseFloat(e.target.value))}
                style={{ flex: 1, accentColor: "var(--accent-amber)", cursor: "pointer" }}
              />
              <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.6rem", color: "var(--text-dim)" }}>1.0</span>
            </div>
          </div>

          {/* Investigator note */}
          <div style={{
            fontFamily:   "var(--font-mono)",
            fontSize:     "0.62rem",
            lineHeight:   1.5,
            color:        "var(--text-dim)",
            background:   "var(--bg-elevated)",
            border:       "1px solid var(--border-dim)",
            borderRadius: "2px",
            padding:      "7px 9px",
          }}>
            ℹ️ 'investigator' source cannot be overwritten by automation.
          </div>

          {/* Error / success */}
          {error && (
            <div style={{
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              color:        "var(--accent-red)",
              background:   "rgba(229,57,53,0.07)",
              border:       "1px solid rgba(229,57,53,0.3)",
              borderRadius: "2px",
              padding:      "6px 9px",
            }}>
              {error}
            </div>
          )}
          {success && (
            <div style={{
              fontFamily:   "var(--font-mono)",
              fontSize:     "var(--text-xs)",
              color:        "var(--accent-green)",
              background:   "rgba(16,185,129,0.08)",
              border:       "1px solid rgba(16,185,129,0.3)",
              borderRadius: "2px",
              padding:      "6px 9px",
            }}>
              ✓ Label saved
            </div>
          )}
        </div>

        {/* Footer actions */}
        <div style={{
          display:      "flex",
          gap:          "10px",
          padding:      "12px 16px",
          borderTop:    "1px solid var(--border-normal)",
        }}>
          <button
            onClick={handleClose}
            disabled={isSubmitting}
            style={{
              flex:          1,
              fontFamily:    "var(--font-mono)",
              fontSize:      "var(--text-xs)",
              letterSpacing: "0.08em",
              color:         "var(--text-secondary)",
              background:    "none",
              border:        "1px solid var(--border-normal)",
              borderRadius:  "2px",
              padding:       "9px 0",
              cursor:        isSubmitting ? "not-allowed" : "pointer",
            }}
          >
            CANCEL
          </button>
          <button
            onClick={handleSave}
            disabled={isSubmitting || success}
            style={{
              flex:          1,
              fontFamily:    "var(--font-mono)",
              fontSize:      "var(--text-xs)",
              letterSpacing: "0.08em",
              fontWeight:    700,
              color:         (isSubmitting || success) ? "var(--accent-amber)" : "#000",
              background:    (isSubmitting || success) ? "rgba(232,152,32,0.08)" : "var(--accent-amber)",
              border:        (isSubmitting || success) ? "1px solid var(--accent-amber)" : "none",
              borderRadius:  "2px",
              padding:       "9px 0",
              cursor:        (isSubmitting || success) ? "not-allowed" : "pointer",
            }}
          >
            {isSubmitting ? "SAVING…" : success ? "SAVED" : "SAVE LABEL"}
          </button>
        </div>
      </div>
    </div>
  );
}
