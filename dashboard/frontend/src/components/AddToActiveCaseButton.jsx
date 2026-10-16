import { useState } from "react";
import { useActiveCase } from "../ActiveCaseContext.jsx";
import { addWorkflowArtifact } from "./workflowArtifacts.js";

export default function AddToActiveCaseButton({ artifactType, refId, payload }) {
  const { activeCaseId } = useActiveCase();
  const [saving, setSaving] = useState(false);
  const [savedCaseId, setSavedCaseId] = useState(null);
  const [error, setError] = useState("");
  const hasWalletIdentity = !!payload?.address && !!payload?.chain;
  const alreadySaved = savedCaseId === activeCaseId && activeCaseId != null;
  const disabled = saving || !activeCaseId || !hasWalletIdentity || !refId || alreadySaved;
  const label = !activeCaseId
    ? "SET ACTIVE CASE"
    : !hasWalletIdentity || !refId
      ? "SOURCE DETAILS UNAVAILABLE"
      : alreadySaved ? "ADDED TO CASE" : saving ? "ADDING..." : "ADD TO CASE";

  async function save() {
    if (disabled) return;
    setSaving(true);
    setError("");
    try {
      await addWorkflowArtifact({
        caseId: activeCaseId,
        artifactType,
        refId,
        payload: {
          ...payload,
          address: String(payload.address).toLowerCase(),
          chain: String(payload.chain).trim().toLowerCase(),
        },
      });
      setSavedCaseId(activeCaseId);
    } catch (e) {
      setError(e.message || "Could not add item to the active case");
    } finally {
      setSaving(false);
    }
  }

  return (
    <span style={{ display: "inline-flex", flexDirection: "column", gap: "3px" }}>
      <button
        type="button"
        onClick={save}
        disabled={disabled}
        title={!activeCaseId ? "Choose an active case in the header" : undefined}
        style={{
          fontFamily: "var(--font-mono)",
          fontSize: "0.58rem",
          letterSpacing: "0.05em",
          color: disabled ? "var(--text-dim)" : "var(--text-secondary)",
          background: "transparent",
          border: "1px solid var(--border-normal)",
          borderRadius: "2px",
          padding: "4px 8px",
          cursor: disabled ? "not-allowed" : "pointer",
          opacity: disabled ? 0.65 : 1,
        }}
      >
        {label}
      </button>
      {error && (
        <span role="alert" style={{ fontFamily: "var(--font-mono)", fontSize: "0.56rem", color: "var(--accent-red)" }}>
          {error}
        </span>
      )}
    </span>
  );
}
