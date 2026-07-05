/**
 * compareInvestigate.js — pure decision logic for CompareTab's in-place
 * investigate flow. Kept separate from CompareTab.jsx (which owns fetch/
 * timer/localStorage side effects) so the actual branching logic — "what do
 * we do with this /status response", "how do we treat a side restored from
 * localStorage" — can be unit tested without React or fetch.
 */

// NEW: CompareInvestigateInPlace
export const INVESTIGATE_TIMEOUT_MS = 4 * 60 * 1000;

/**
 * Given a response from GET /api/investigate/status/<job_id>, decide what
 * the poller should do next.
 *   - "poll"          keep polling (still running, or a transient miss)
 *   - "check-address" job finished — go read investigation_summary via
 *                      fetchInvestigationSummary({address})
 *   - "failed"         job errored or was cancelled — surface Retry
 *
 * httpStatus 404 means the job vanished from the server's in-memory `jobs`
 * dict (most commonly a server restart) — not necessarily a failure, since
 * the investigation may well have finished and been written to disk before
 * the restart. Treat it the same as "done": go check by address rather than
 * declaring failure outright.
 */
export function nextPollAction({ httpStatus, status } = {}) {
  if (httpStatus === 404) return "check-address";
  if (httpStatus !== 200) return "poll"; // transient network/server hiccup — retry
  switch (status) {
    case "running":
      return "poll";
    case "done":
      return "check-address";
    case "error":
    case "cancelled":
      return "failed";
    default:
      return "poll";
  }
}

export function hasTimedOut(startedAt, now = Date.now(), timeoutMs = INVESTIGATE_TIMEOUT_MS) {
  if (!startedAt) return false;
  return now - startedAt >= timeoutMs;
}

/**
 * Decide how a single Compare side should render right after
 * localStorage-restore + the initial by-address re-check (spec: "restore
 * the address inputs, re-check result-by-address for each ... and resume
 * polling any side whose persisted job is still running").
 *   - "has-data"    the by-address check found a summary — render it,
 *                    regardless of any stale persisted job
 *   - "resume-poll" no data yet, but a job was left in flight — keep polling it
 *   - "idle"        nothing to show and nothing in flight — plain empty state
 */
export function planRestoredSide({ hasData, persistedJob } = {}) {
  if (hasData) return "has-data";
  if (persistedJob && persistedJob.jobId) return "resume-poll";
  return "idle";
}
