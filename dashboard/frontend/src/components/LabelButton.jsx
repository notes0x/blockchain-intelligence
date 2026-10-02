/**
 * LabelButton — a small utility action that opens the LabelModal for a given
 * address. Deliberately low-prominence (text-secondary, hover text-primary);
 * it is never the primary CTA in any view. Renders nothing without a handler
 * or address so it can be dropped in conditionally.
 */
export default function LabelButton({ address, chain = "ethereum", onLabelAddress, style }) {
  if (!onLabelAddress || !address) return null;
  return (
    <button
      onClick={(e) => { e.stopPropagation(); onLabelAddress(address, chain); }}
      title="Label this address"
      style={{
        display:       "inline-flex",
        alignItems:    "center",
        gap:           "4px",
        fontFamily:    "var(--font-mono)",
        fontSize:      "0.60rem",
        letterSpacing: "0.06em",
        color:         "var(--text-secondary)",
        background:    "none",
        border:        "none",
        cursor:        "pointer",
        padding:       0,
        transition:    "color 0.12s",
        ...style,
      }}
      onMouseEnter={(e) => { e.currentTarget.style.color = "var(--text-primary)"; }}
      onMouseLeave={(e) => { e.currentTarget.style.color = "var(--text-secondary)"; }}
    >
      🏷 Label
    </button>
  );
}
