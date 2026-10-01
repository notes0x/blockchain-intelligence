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

/**
 * Read canonical result metadata while remaining compatible with summaries
 * created before the result envelope was introduced.
 */
export function getResultMetadata(result) {
  if (!result || typeof result !== "object") return null;
  return {
    schemaVersion: result.schema_version || null,
    resultType: result.result_type || null,
    resultId: result.result_id || null,
    status: result.status || null,
    generatedAt: result.generated_at || null,
    request: result.request || null,
    warnings: Array.isArray(result.warnings) ? result.warnings : [],
    errors: Array.isArray(result.errors) ? result.errors : [],
    evidence: result.evidence || null,
    webIntelligence: result.web_intelligence || null,
  };
}

export async function runWebIntelligence({
  address,
  chain = "ethereum",
  resultId,
  relatedAddresses = [],
} = {}) {
  const response = await fetch("/api/investigate/web-intelligence", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      address,
      chain,
      result_id: resultId,
      related_addresses: relatedAddresses,
    }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error || "Web intelligence request failed");
  }
  return payload;
}

export async function compareWebIntelligence({
  evidenceIds = [],
  address,
  chain = "ethereum",
} = {}) {
  const response = await fetch("/api/investigate/web-intelligence/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      evidence_ids: evidenceIds,
      address,
      chain,
    }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error || "Source comparison could not be completed");
  }
  return payload;
}

export async function addWebEvidenceToCase({ caseId, address, chain = "ethereum", mention } = {}) {
  const response = await fetch(`/api/cases/${caseId}/artifacts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      artifact_type: "web_evidence",
      ref_id: address,
      payload: {
        evidence_id: mention?.evidence_id,
        chain,
        title: mention?.title,
        source_url: mention?.url,
        source_domain: mention?.source_domain,
        source_type: mention?.source_type,
        relevance: mention?.relevance,
        published_at: mention?.published_at,
        snippet: mention?.snippet || "",
        claim_status: "reported",
      },
    }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error || "Web evidence could not be attached to the case");
  }
  return payload;
}

export async function reviewWebMention({
  evidenceId,
  address,
  chain = "ethereum",
  disposition,
  notes = "",
} = {}) {
  const response = await fetch("/api/investigate/web-intelligence/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      evidence_id: evidenceId,
      address,
      chain,
      disposition,
      notes,
    }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error || "Evidence review could not be saved");
  }
  return payload;
}

export async function reviewWebContradiction({
  evidenceAId,
  evidenceBId,
  address,
  chain = "ethereum",
  disposition,
  resultId,
  caseId,
} = {}) {
  const response = await fetch("/api/investigate/web-intelligence/contradiction-review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      evidence_a_id: evidenceAId,
      evidence_b_id: evidenceBId,
      address,
      chain,
      disposition,
      result_id: resultId,
      case_id: caseId,
    }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(payload?.error || "Contradiction review could not be saved");
  }
  return payload;
}
