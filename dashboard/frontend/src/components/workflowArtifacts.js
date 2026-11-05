export async function createCase({ title, description = "", seedAddress = null, seedChain = null, priority = "REVIEW" }) {
  const response = await fetch("/api/cases", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: String(title || "").trim(),
      description: String(description || "").trim() || null,
      seed_address: seedAddress ? String(seedAddress).trim().toLowerCase() : null,
      seed_chain: seedChain ? String(seedChain).trim().toLowerCase() : null,
      priority,
    }),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Could not create case");
  return body;
}

export async function addWorkflowArtifact({ caseId, artifactType, refId, payload }) {
  const response = await fetch(`/api/cases/${caseId}/artifacts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ artifact_type: artifactType, ref_id: refId, payload }),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Could not add item to the active case");
  return body;
}
