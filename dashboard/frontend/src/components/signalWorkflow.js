export function splitDraftClaims(draft) {
  return String(draft || "")
    .replace(/^\s*[12]\/2:\s*/gm, "")
    .trim()
    .split(/\n+/)
    .flatMap((line) => line.split(/(?<!\d)[.!?](?:["')\]]*)\s+(?=[A-Z0-9])/))
    .map((claim) => claim.trim())
    .filter(Boolean);
}

export function claimSelectionsForDraft(draft, savedClaims = []) {
  const claims = splitDraftClaims(draft);
  return claims.map((text, index) => {
    const saved = savedClaims[index];
    return {
      text,
      evidence_ids: saved?.text === text && Array.isArray(saved.evidence_ids)
        ? saved.evidence_ids
        : [],
    };
  });
}
