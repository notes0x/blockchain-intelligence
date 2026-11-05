import { useEffect, useState } from "react";
import { useActiveCase } from "../ActiveCaseContext.jsx";
import { addWorkflowArtifact, createCase } from "./workflowArtifacts.js";

const CHAINS = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];
const M = { fontFamily: "var(--font-mono)" };
const fieldStyle = {
  ...M, width: "100%", boxSizing: "border-box", background: "var(--bg-input)",
  border: "1px solid var(--border-normal)", borderRadius: "2px",
  color: "var(--text-primary)", fontSize: "0.65rem", padding: "7px 9px",
};
const buttonStyle = {
  ...M, color: "var(--accent-amber)", background: "rgba(232,152,32,0.08)",
  border: "1px solid rgba(232,152,32,0.4)", borderRadius: "2px",
  cursor: "pointer", fontSize: "0.62rem", fontWeight: 700,
  letterSpacing: "0.06em", padding: "6px 10px",
};

export default function SaveInvestigationToCase({ summary, jobId, address, chain, priority }) {
  const { activeCaseId, activeCaseName, setActiveCase } = useActiveCase();
  const [open, setOpen] = useState(false);
  const [cases, setCases] = useState([]);
  const [casesLoading, setCasesLoading] = useState(false);
  const [casesError, setCasesError] = useState("");
  const [casesRefresh, setCasesRefresh] = useState(0);
  const [caseId, setCaseId] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [savedCase, setSavedCase] = useState(null);

  const sourceAddress = summary?.address || address || "";
  const sourceChain = String(summary?.chain || chain || "").trim().toLowerCase();
  const refId = jobId || summary?.result_id || summary?.resultId || "";
  const payload = {
    ...summary,
    address: String(sourceAddress).toLowerCase(),
    chain: sourceChain,
  };

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setCasesLoading(true);
    setCasesError("");
    fetch("/api/cases")
      .then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || "Could not load cases");
        return body;
      })
      .then(body => {
        if (cancelled) return;
        const available = (body.cases || []).filter(c => !c.archived_at && c.status !== "closed");
        setCases(available);
        const active = available.find(c => String(c.id) === String(activeCaseId));
        setCaseId(active ? String(active.id) : "");
      })
      .catch(e => {
        if (!cancelled) setCasesError(e.message || "Could not load cases");
      })
      .finally(() => {
        if (!cancelled) setCasesLoading(false);
      });
    return () => { cancelled = true; };
  }, [open, activeCaseId, casesRefresh]);

  async function save() {
    if (saving || !sourceAddress || !sourceChain || !refId) return;
    setSaving(true);
    setError("");
    try {
      let targetId = caseId;
      let targetTitle = cases.find(c => String(c.id) === String(caseId))?.title || "";
      if (caseId === "__new__") {
        const title = newTitle.trim();
        if (!title) {
          setError("Enter a case title.");
          return;
        }
        const created = await createCase({
          title,
          description: newDescription,
          seedAddress: sourceAddress,
          seedChain: sourceChain,
          priority,
        });
        targetId = String(created.id);
        targetTitle = created.title || title;
        setCases(current => [created, ...current]);
        setCaseId(targetId);
        setActiveCase(created.id, targetTitle);
      }
      if (!targetId) {
        setError("Choose a case or select “Create a new case”.");
        return;
      }
      await addWorkflowArtifact({
        caseId: targetId,
        artifactType: "investigation_result",
        refId: String(refId),
        payload,
      });
      setSavedCase({ id: targetId, title: targetTitle || activeCaseName || `Case #${targetId}` });
    } catch (e) {
      setError(e.message || "Could not save investigation to case");
    } finally {
      setSaving(false);
    }
  }

  if (!summary) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "7px", alignItems: "flex-end" }}>
      <button type="button" onClick={() => { setOpen(value => !value); setError(""); }}
        style={buttonStyle}>
        {savedCase ? `SAVED TO ${savedCase.title}` : "SAVE INVESTIGATION TO CASE"}
      </button>
      {open && (
        <div style={{ width: "min(360px, 75vw)", display: "flex", flexDirection: "column", gap: "8px",
          padding: "10px", background: "var(--bg-card)", border: "1px solid var(--border-normal)",
          borderRadius: "2px", textAlign: "left" }}>
          <div style={{ ...M, fontSize: "0.62rem", color: "var(--text-secondary)" }}>
            Save this completed result snapshot. This does not rerun the investigation.
          </div>
          {casesLoading ? (
            <div style={{ ...M, fontSize: "0.62rem", color: "var(--text-dim)" }}>Loading cases…</div>
          ) : casesError ? (
            <div role="alert" style={{ ...M, fontSize: "0.62rem", color: "var(--accent-red, #e53935)" }}>
              {casesError}
              <button type="button" onClick={() => setCasesRefresh(value => value + 1)}
                style={{ ...M, display: "block", color: "var(--accent-amber)", background: "none",
                  border: "none", cursor: "pointer", padding: "4px 0" }}>RETRY</button>
            </div>
          ) : (
            <>
              <label style={{ ...M, display: "flex", flexDirection: "column", gap: "4px",
                fontSize: "0.58rem", color: "var(--text-dim)" }}>
                SAVE TO
                <select aria-label="Save investigation to case" value={caseId}
                  onChange={event => { setCaseId(event.target.value); setError(""); }}
                  style={fieldStyle}>
                  <option value="">Choose a case…</option>
                  {cases.map(c => <option key={c.id} value={c.id}>
                    {c.title}{String(c.id) === String(activeCaseId) ? " (active)" : ""}
                  </option>)}
                  <option value="__new__">＋ Create a new case</option>
                </select>
              </label>
              {caseId === "__new__" && (
                <>
                  <input autoFocus aria-label="New case title" value={newTitle}
                    onChange={event => setNewTitle(event.target.value)}
                    placeholder="New case title" style={fieldStyle} />
                  <textarea aria-label="New case description" value={newDescription}
                    onChange={event => setNewDescription(event.target.value)}
                    placeholder="Description (optional)" rows={2} style={{ ...fieldStyle, resize: "vertical" }} />
                  <div style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)" }}>
                    Seed wallet: {sourceAddress} · {sourceChain}
                  </div>
                </>
              )}
              {error && <div role="alert" style={{ ...M, fontSize: "0.60rem", color: "var(--accent-red, #e53935)" }}>{error}</div>}
              <button type="button" onClick={save} disabled={saving || casesLoading || !refId || !sourceChain}
                style={{ ...buttonStyle, alignSelf: "flex-start", opacity: saving || !refId || !sourceChain ? 0.6 : 1 }}>
                {saving ? "SAVING…" : "SAVE SNAPSHOT"}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
