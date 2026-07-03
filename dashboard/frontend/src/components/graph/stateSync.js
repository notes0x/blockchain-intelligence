// NEW: ServerSideState — write-through sync between localStorage and the
// server-backed /api/state/<key> store. Local storage stays the fast,
// always-available cache (reads/writes there are synchronous and unchanged);
// the server becomes the durable source of truth for state that must survive
// a cache clear or a different machine. If the server is unreachable, every
// function here fails silently and the caller's existing localStorage value
// keeps working exactly as it did before this module existed.

const PUSH_DEBOUNCE_MS = 800;
const pushTimers = new Map();

/** Fetch the server copy of `key`. Returns undefined if unset/unreachable —
 * callers should treat that as "no server value yet, keep using local". */
export async function fetchServerState(key) {
  try {
    const resp = await fetch(`/api/state/${encodeURIComponent(key)}`);
    if (resp.status === 404) return undefined;
    if (!resp.ok) return undefined;
    const body = await resp.json();
    return body.value;
  } catch {
    return undefined;
  }
}

/** Debounced, fire-and-forget push of `value` to the server under `key`.
 * Coalesces rapid callers (e.g. drag-tick position updates) into one PUT. */
export function pushServerState(key, value) {
  clearTimeout(pushTimers.get(key));
  const timer = setTimeout(() => {
    pushTimers.delete(key);
    fetch(`/api/state/${encodeURIComponent(key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ value }),
    }).catch(() => { /* server unavailable — local cache already has it */ });
  }, PUSH_DEBOUNCE_MS);
  pushTimers.set(key, timer);
}

/** Push immediately (no debounce) — for one-shot, low-frequency writes. */
export function pushServerStateNow(key, value) {
  clearTimeout(pushTimers.get(key));
  pushTimers.delete(key);
  fetch(`/api/state/${encodeURIComponent(key)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ value }),
  }).catch(() => {});
}
