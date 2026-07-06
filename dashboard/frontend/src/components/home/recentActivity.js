// NEW: HomeDispatcher — frontend-only recent-activity ledger for the Home
// tab's Resume lane. Tools record an entry when a job starts; Home reads the
// list back. Lives entirely in localStorage (survives Flask restarts, unlike
// the server's in-memory jobs dict) — no backend involvement by design.

const STORAGE_KEY = "home_recent_activity";
const MAX_ENTRIES = 20;

export function loadRecentActivity() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

// entry: { type: "trace"|"investigate"|"compare", address?, display?, chain?, direction?, timestamp }
// `display` is a pre-formatted label for entries without a single address
// (compare pairs). Pure list update, exported separately so it can be
// unit-tested without a DOM.
const entryKey = (e) => `${e.type}|${e.address || ""}|${e.display || ""}`;

export function appendActivity(list, entry) {
  if (!entry || !entry.type) return list;
  // A re-run of the same tool+target replaces its older entry rather than
  // stacking duplicates at the top of the Resume lane.
  const dedup = list.filter((e) => entryKey(e) !== entryKey(entry));
  return [entry, ...dedup].slice(0, MAX_ENTRIES);
}

export function recordActivity(entry) {
  try {
    const next = appendActivity(loadRecentActivity(), {
      ...entry,
      timestamp: entry.timestamp ?? Date.now(),
    });
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    /* best effort — Resume lane simply misses this entry */
  }
}
