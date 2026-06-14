/**
 * ScoreBadge — dominant score display with colored left border and 0-100 minibar.
 * size: "sm" | "md" | "lg"
 */
export default function ScoreBadge({ score, size = "md" }) {
  const n = Number(score) || 0;

  const band =
    n >= 90 ? "critical" :
    n >= 60 ? "high"     :
    n >= 35 ? "medium"   : "low";

  const color = {
    critical: "var(--score-critical)",
    high:     "var(--score-high)",
    medium:   "var(--score-medium)",
    low:      "var(--score-low)",
  }[band];

  const fontSize = { sm: "0.813rem", md: "1rem", lg: "1.375rem" }[size] ?? "1rem";

  return (
    <div
      className={band === "critical" ? "score-badge-critical" : ""}
      style={{
        display: "inline-flex",
        flexDirection: "column",
        gap: "3px",
        borderLeft: `2px solid ${color}`,
        paddingLeft: "6px",
      }}
    >
      <span
        style={{
          fontFamily:  "var(--font-mono)",
          fontWeight:  700,
          fontSize,
          color,
          lineHeight:  1,
          letterSpacing: "0.02em",
        }}
      >
        {n}
      </span>
      <div
        style={{
          width: "28px",
          height: "2px",
          background: "var(--border-normal)",
          position: "relative",
          borderRadius: 0,
        }}
      >
        <div
          style={{
            position: "absolute",
            left: 0,
            top: 0,
            height: "100%",
            width: `${Math.min(n, 100)}%`,
            background: color,
          }}
        />
      </div>
    </div>
  );
}
