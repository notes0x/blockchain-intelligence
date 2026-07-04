/**
 * NEW: DurableInvestigateResult — investigation_summary.json is written to
 * disk keyed by address, but the job_id-based route it used to be fetched
 * through depends on the server's in-memory `jobs` dict, which is empty
 * after a restart. Try the job_id route first (fresher for an in-flight or
 * just-completed run), then fall back to the address-keyed route, which
 * reads the artifact straight off disk and works regardless of server
 * restarts or job age. Shared by ScoreCard, InvestigateIntelPanel, and
 * CompareTab so all three "Investigate result" surfaces survive a restart
 * the same way.
 */
export async function fetchInvestigationSummary({ jobId, address } = {}) {
  if (jobId) {
    try {
      const r = await fetch(`/api/investigate/result/${jobId}`);
      if (r.ok) return await r.json();
    } catch { /* fall through to address lookup */ }
  }
  const addr = (address || "").trim();
  if (addr) {
    try {
      const r = await fetch(`/api/investigate/result/by-address/${addr}`);
      if (r.ok) return await r.json();
    } catch { /* no data available from either route */ }
  }
  return null;
}
