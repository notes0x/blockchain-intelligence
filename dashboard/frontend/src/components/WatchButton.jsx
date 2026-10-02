import { useState, useEffect, useCallback } from "react";

/**
 * WatchButton — toggles watchlist membership for a chain-scoped address.
 *
 * Props:
 *   address       string    — the address to watch/unwatch
 *   chain         string    — the address's chain (default: ethereum)
 *   label         string    — human label sent to API on add (optional)
 *   notes         string    — investigator notes (optional)
 *   onWatchChange fn(bool)  — callback called after toggle with new state (optional)
 *   size          "sm"|"md" — button size variant (default: "sm")
 */
export function WatchButton({
  address,
  chain = "ethereum",
  label = "",
  notes = "",
  onWatchChange,
  size = "sm",
}) {
  const [watched, setWatched] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState(null);

  // Check current watch state on mount / address change
  useEffect(() => {
    if (!address) { setLoading(false); return; }
    setLoading(true);
    setError(null);
    fetch(`/api/watchlist/check/${address}?chain=${encodeURIComponent(chain)}`)
      .then(r => r.json())
      .then(d => { setWatched(d.watched); setLoading(false); })
      .catch(() => { setLoading(false); setError("err"); });
  }, [address, chain]);

  const toggle = useCallback(async () => {
    if (!address || loading) return;
    setLoading(true);
    setError(null);
    try {
      if (watched) {
        await fetch(
          `/api/watchlist/${address}?chain=${encodeURIComponent(chain)}`,
          { method: "DELETE" },
        );
        setWatched(false);
        if (onWatchChange) onWatchChange(false);
      } else {
        await fetch("/api/watchlist/add", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            address,
            chain,
            label:    label || address.slice(0, 10) + "…",
            notes,
            added_by: "dashboard",
          }),
        });
        setWatched(true);
        if (onWatchChange) onWatchChange(true);
      }
    } catch {
      setError("err");
    } finally {
      setLoading(false);
    }
  }, [address, chain, watched, loading, label, notes, onWatchChange]);

  const cls = [
    "watch-btn",
    size === "sm" ? "watch-btn--sm" : "watch-btn--md",
    watched  ? "watch-btn--active"  : "",
    loading  ? "watch-btn--loading" : "",
    error    ? "watch-btn--error"   : "",
  ].filter(Boolean).join(" ");

  return (
    <button
      className={cls}
      onClick={toggle}
      disabled={loading || !address}
      title={watched ? "Remove from watchlist" : "Add to watchlist"}
      aria-label={watched ? "Stop watching" : "Watch address"}
    >
      {loading ? "…" : watched ? "👁 Watching" : "👁 Watch"}
    </button>
  );
}
