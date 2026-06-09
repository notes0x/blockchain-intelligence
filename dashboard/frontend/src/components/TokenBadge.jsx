/**
 * TokenBadge — monospace terminal-style token tag.
 * Applies USDC/USDT/ETH color coding via CSS vars.
 */
export default function TokenBadge({ symbol }) {
  const s = (symbol || "").toUpperCase();

  let bg, color;
  if (s === "USDC") {
    bg = "var(--token-usdc-bg)";
    color = "var(--token-usdc-text)";
  } else if (s === "USDT") {
    bg = "var(--token-usdt-bg)";
    color = "var(--token-usdt-text)";
  } else if (s === "ETH" || s === "WETH") {
    bg = "var(--token-eth-bg)";
    color = "var(--token-eth-text)";
  } else {
    bg = "rgba(255,255,255,0.05)";
    color = "var(--text-secondary)";
  }

  if (!s) return null;

  return (
    <span
      style={{
        background:    bg,
        color,
        fontFamily:    "var(--font-mono)",
        fontSize:      "0.65rem",
        fontWeight:    700,
        padding:       "1px 6px",
        letterSpacing: "0.06em",
        borderRadius:  "2px",
        textTransform: "uppercase",
        lineHeight:    1.7,
        display:       "inline-block",
        flexShrink:    0,
      }}
    >
      {s}
    </span>
  );
}
