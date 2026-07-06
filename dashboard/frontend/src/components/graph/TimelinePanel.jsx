/**
 * TimelinePanel
 * Temporal playback control for the trace graph. Owns its own playback state
 * (position / playing / speed) and reports position changes up via onTimeChange.
 * TraceGraph applies the D3 opacity filter in response — no React state for the
 * timeline position lives in TraceGraph.
 *
 * Props:
 *   timelineData   object  — { minTime, maxTime, totalRange, timestampedCount, totalCount }
 *                            from buildTimelineData(edges); may be null
 *   onTimeChange   fn(ms)  — called when scrubber position changes; TraceGraph
 *                            applies applyTimeline(ms, selRef.current, edges)
 *   onClose        fn      — close timeline and clear filter
 */
import { useState, useEffect, useRef } from "react";
import { formatTimelineTime } from "./useTimeline.js";

const CONTAINER_STYLE = {
  // right clears the Minimap (200px wide at right:12, taller than this band)
  // so the scrubber's tail never runs underneath it.
  position: "absolute", bottom: 50, left: 55, right: 236,
  height: "auto", zIndex: 25,
  background: "rgba(13,15,22,0.92)", backdropFilter: "blur(6px)",
  border: "1px solid var(--border-normal)", borderRadius: 4,
  padding: "10px 14px",
};

const LABEL_STYLE = {
  fontFamily: "var(--font-mono)", fontSize: "0.55rem",
  letterSpacing: "0.12em", color: "var(--text-secondary)",
};

export default function TimelinePanel({ timelineData, onTimeChange, onClose }) {
  const [position, setPosition] = useState(0);   // 0.0 – 1.0 normalized
  const [playing,  setPlaying]  = useState(false);
  const [speed,    setSpeed]    = useState(1);    // multiplier

  const intervalRef = useRef(null);

  // Derived (guarded — timelineData may be null)
  const minTime    = timelineData?.minTime    ?? 0;
  const maxTime    = timelineData?.maxTime    ?? 0;
  // NEW: TimelineReplay — the scrubber runs over the VIRTUAL range: a short
  // intro before the first event (blank stage → seed entrance), the on-chain
  // act, then an annotation act after maxTime when the analyst has placed
  // labels/images. Position 0 sits 1ms before the seed's entrance, so the
  // canvas starts completely blank and PLAY opens on the seed.
  const virtualMin = timelineData?.virtualMin ?? minTime;
  const virtualMax = timelineData?.virtualMax ?? maxTime;
  const hasAnnAct  = (timelineData?.annSpanMs ?? 0) > 0;
  const currentMs  = virtualMin + position * (virtualMax - virtualMin) - (position === 0 ? 1 : 0);

  // Start/stop play loop — full traverse at 1× takes 30s (300 ticks @ 10/s)
  useEffect(() => {
    if (playing) {
      intervalRef.current = setInterval(() => {
        setPosition(prev => {
          const next = prev + speed / 300;
          if (next >= 1) {
            setPlaying(false);
            return 1;
          }
          return next;
        });
      }, 100); // 10 ticks per second
    } else {
      clearInterval(intervalRef.current);
    }
    return () => clearInterval(intervalRef.current);
  }, [playing, speed]);

  // Notify TraceGraph when position changes
  useEffect(() => {
    onTimeChange?.(currentMs);
  }, [currentMs]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── No timestamp data — minimal panel ──────────────────────────────
  if (!timelineData) {
    return (
      <div style={CONTAINER_STYLE}>
        <div style={{ display: "flex", justifyContent: "space-between",
                      alignItems: "center", marginBottom: 6 }}>
          <span style={LABEL_STYLE}>TIMELINE</span>
          <button onClick={onClose} style={{
            background: "none", border: "none", cursor: "pointer", padding: 0,
            color: "var(--text-secondary)", fontSize: 12, lineHeight: 1,
          }}
            onMouseEnter={e => e.currentTarget.style.color = "var(--text-primary)"}
            onMouseLeave={e => e.currentTarget.style.color = "var(--text-secondary)"}
          >✕</button>
        </div>
        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.6rem",
                       color: "var(--text-secondary)" }}>
          No timestamp data available for this trace.
        </span>
      </div>
    );
  }

  return (
    <div style={CONTAINER_STYLE}>
      {/* Header row */}
      <div style={{ display: "flex", justifyContent: "space-between",
                    alignItems: "center", marginBottom: 6 }}>
        <span style={LABEL_STYLE}>TIMELINE</span>
        <button onClick={onClose} style={{
          background: "none", border: "none", cursor: "pointer", padding: 0,
          color: "var(--text-secondary)", fontSize: 12, lineHeight: 1,
        }}
          onMouseEnter={e => e.currentTarget.style.color = "var(--text-primary)"}
          onMouseLeave={e => e.currentTarget.style.color = "var(--text-secondary)"}
        >✕</button>
      </div>

      {/* Scrubber row */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.55rem",
                       color: "var(--text-secondary)", whiteSpace: "nowrap", minWidth: 72 }}>
          {formatTimelineTime(minTime)}
        </span>

        <input
          type="range" min={0} max={1000} step={1}
          value={Math.round(position * 1000)}
          onChange={e => {
            const p = parseInt(e.target.value) / 1000;
            setPosition(p);
            setPlaying(false); // pause on manual scrub
          }}
          style={{ flex: 1, accentColor: "var(--accent-amber)", cursor: "pointer" }}
        />

        <span style={{ fontFamily: "var(--font-mono)", fontSize: "0.55rem",
                       color: "var(--text-secondary)", whiteSpace: "nowrap", minWidth: 72,
                       textAlign: "right" }}>
          {formatTimelineTime(maxTime)}{hasAnnAct ? " · +notes" : ""}
        </span>
      </div>

      {/* Controls row */}
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        {/* Play/pause */}
        <button
          onClick={() => {
            if (position >= 1) setPosition(0); // restart from beginning if at end
            setPlaying(p => !p);
          }}
          style={{
            background: playing ? "rgba(232,152,32,0.15)" : "transparent",
            border: `1px solid ${playing ? "var(--accent-amber)" : "var(--border-normal)"}`,
            borderRadius: 3, padding: "3px 10px", cursor: "pointer",
            color: playing ? "var(--accent-amber)" : "var(--text-secondary)",
            fontFamily: "var(--font-mono)", fontSize: "0.55rem", letterSpacing: "0.08em",
          }}
        >
          {playing ? "⏸ PAUSE" : position >= 1 ? "↺ REPLAY" : "▶ PLAY"}
        </button>

        {/* Speed selector */}
        <div style={{ display: "flex", gap: 4 }}>
          {[1, 2, 5].map(s => (
            <button key={s}
              onClick={() => setSpeed(s)}
              style={{
                background: speed === s ? "rgba(232,152,32,0.12)" : "transparent",
                border: `1px solid ${speed === s ? "var(--accent-amber)" : "var(--border-dim)"}`,
                borderRadius: 2, padding: "2px 7px", cursor: "pointer",
                color: speed === s ? "var(--accent-amber)" : "var(--text-secondary)",
                fontFamily: "var(--font-mono)", fontSize: "0.5rem",
              }}
            >{s}×</button>
          ))}
        </div>

        {/* Edge count indicator */}
        <span style={{ marginLeft: "auto", fontFamily: "var(--font-mono)",
                       fontSize: "0.52rem", color: "var(--text-secondary)" }}>
          {timelineData.timestampedCount} timestamped edges
          {timelineData.totalCount > timelineData.timestampedCount &&
            ` · ${timelineData.totalCount - timelineData.timestampedCount} always visible`}
        </span>
      </div>
    </div>
  );
}
