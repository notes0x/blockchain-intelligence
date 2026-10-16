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
