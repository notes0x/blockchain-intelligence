import { useState, useEffect } from "react";
import { parseTags } from "./annotationTags.js";
import { resolveDefaultCase } from "./resolveDefaultCase.js";
// NEW: ActiveCase — the case selector now defaults to the active case when
// set, falling back to the existing per-browser last-picked case.
import { useActiveCase } from "../../ActiveCaseContext.jsx";

/**
 * AnnotationEditor — "add notes + tags to a specific address or transaction,
 * persisted into the case file." Reuses the Phase-10 note case artifact
 * rather than a new store: a node/tx annotation IS a note artifact with
 * ref_id = the address or tx_hash and payload = { text, tags, target_type }.
 *
 * NEW: NodeTxAnnotations — an annotation needs a target case; the selector
 * below still lets every annotation override its target independently.
 * NEW: ActiveCase — the selector's initial default is now
 * resolveDefaultCase(activeCaseId, lastPickedCaseId): the case you're
 * currently working in (ActiveCaseContext) wins when set, falling back to
 * this component's own per-browser "last picked" memory (predating active-
 * case) so existing behavior is preserved for anyone who hasn't set one.
 *
 * Shared by graph/NodeIntelPanel.jsx (targetType="node", refId=address) and
 * graph/EdgeInvestigationPanel.jsx (targetType="transaction", refId=tx_hash)
 * — each is a self-contained "Section"-shaped block, not a full page, so it
 * composes into either panel without touching their existing structure.
 */

const LAST_CASE_KEY = "annotation_last_case_id";

const C = {
  borderN: "var(--border-normal, #2A3142)",
  borderD: "var(--border-dim, #1E2433)",
  textP:   "var(--text-primary, #E2E8F0)",
  textS:   "var(--text-secondary, #64748B)",
  cyan:    "var(--accent-cyan, #00BCD4)",
  amber:   "var(--accent-amber, #E89820)",
  mono:    "var(--font-mono, monospace)",
};

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
}

export default function AnnotationEditor({ refId, targetType }) {
  const { activeCaseId } = useActiveCase();
  const [cases, setCases]         = useState([]);
  const [casesLoaded, setCasesLoaded] = useState(false);
  // NEW: ActiveCase — active case wins, else this component's own
  // per-browser last-picked case, else no default (see resolveDefaultCase.js).
  const [caseId, setCaseId]       = useState(() => {
    let lastPicked = "";
    try { lastPicked = localStorage.getItem(LAST_CASE_KEY) || ""; } catch { /* ignore */ }
    return resolveDefaultCase(activeCaseId, lastPicked);
  });
  const [annotations, setAnnotations] = useState([]);
  const [loadingAnnotations, setLoadingAnnotations] = useState(false);
  const [text, setText]           = useState("");
  const [tagsInput, setTagsInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError]         = useState(null);

  // Case list — fetched once; works under L2_AVAILABLE=false (empty list,
  // selector just stays disabled with a clear placeholder).
  useEffect(() => {
    fetch("/api/cases")
      .then((r) => (r.ok ? r.json() : { cases: [] }))
      .then((d) => setCases(d.cases || []))
      .catch(() => setCases([]))
      .finally(() => setCasesLoaded(true));
  }, []);

  // Existing annotations for this ref_id, scoped to the selected case —
  // the server-side ?ref_id= filter (dashboard/app.py) does the matching.
  useEffect(() => {
    if (!caseId || !refId) { setAnnotations([]); return; }
    let cancelled = false;
    setLoadingAnnotations(true);
    fetch(`/api/cases/${caseId}/artifacts?artifact_type=note&ref_id=${encodeURIComponent(refId)}`)
      .then((r) => (r.ok ? r.json() : { artifacts: [] }))
      .then((d) => { if (!cancelled) setAnnotations(d.artifacts || []); })
      .catch(() => { if (!cancelled) setAnnotations([]); })
      .finally(() => { if (!cancelled) setLoadingAnnotations(false); });
    return () => { cancelled = true; };
  }, [caseId, refId]);

  function selectCase(id) {
    setCaseId(id);
    try { localStorage.setItem(LAST_CASE_KEY, id); } catch { /* best effort */ }
  }

  async function submit() {
    const trimmed = text.trim();
    if (!caseId || !trimmed || !refId) return;
    setSubmitting(true);
    setError(null);
    try {
      const tags = parseTags(tagsInput);
      const r = await fetch(`/api/cases/${caseId}/artifacts`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          artifact_type: "note",
          ref_id: refId,
          payload: { text: trimmed, tags, target_type: targetType },
        }),
      });
      const created = await r.json();
      if (!r.ok) { setError(created.error || "Failed to save annotation"); return; }
      setAnnotations((prev) => [created, ...prev]);
      setText(""); setTagsInput("");
    } catch {
      setError("Failed to save annotation");
    } finally {
      setSubmitting(false);
    }
  }

  if (!refId) return null;

  const inputStyle = {
    fontFamily: C.mono, fontSize: 11, background: "var(--bg-input, #0c1018)",
    border: `1px solid ${C.borderN}`, borderRadius: 3, padding: "6px 8px",
    color: C.textP, outline: "none", width: "100%", boxSizing: "border-box",
  };

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <span style={{ fontSize: 9, color: C.textS, letterSpacing: "0.06em", textTransform: "uppercase", flexShrink: 0 }}>
          Case
        </span>
        <select
          value={caseId}
          onChange={(e) => selectCase(e.target.value)}
          disabled={!casesLoaded || cases.length === 0}
          style={{ ...inputStyle, width: "auto", flex: 1, cursor: cases.length ? "pointer" : "default" }}
        >
          <option value="">
            {!casesLoaded ? "loading…" : cases.length === 0 ? "no cases available" : "— pick a case —"}
          </option>
          {cases.map((c) => (
            <option key={c.id} value={c.id}>{c.title}</option>
          ))}
        </select>
      </div>

      {caseId && (
        <>
          {loadingAnnotations ? (
            <div style={{ fontSize: 10, color: C.textS, marginBottom: 8 }}>Loading annotations…</div>
          ) : annotations.length > 0 ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 10 }}>
              {annotations.map((a) => {
                const p = a.payload || {};
                return (
                  <div key={a.id} style={{ border: `1px solid ${C.borderD}`, borderRadius: 3, padding: "6px 8px" }}>
                    <div style={{ fontSize: 11, color: C.textP, whiteSpace: "pre-wrap" }}>{p.text}</div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 4, alignItems: "center" }}>
                      {(p.tags || []).map((t) => (
                        <span key={t} style={{ fontSize: 9, color: C.cyan, border: `1px solid ${C.cyan}`,
                          borderRadius: 2, padding: "1px 5px" }}>{t}</span>
                      ))}
                      <span style={{ fontSize: 9, color: C.textS, marginLeft: "auto" }}>{fmtDate(a.created_at)}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div style={{ fontSize: 10, color: C.textS, marginBottom: 8 }}>No annotations yet for this case.</div>
          )}

          <textarea
            value={text} onChange={(e) => setText(e.target.value)}
            placeholder={`Add a note about this ${targetType === "transaction" ? "transaction" : "address"}…`}
            rows={2} style={{ ...inputStyle, resize: "vertical", marginBottom: 6 }}
          />
          <div style={{ display: "flex", gap: 6 }}>
            <input
              value={tagsInput} onChange={(e) => setTagsInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }}
              placeholder="tags, comma-separated"
              style={{ ...inputStyle, flex: 1 }}
            />
            <button
              onClick={submit} disabled={submitting || !text.trim()}
              style={{ fontFamily: C.mono, fontSize: 11, padding: "6px 12px", borderRadius: 3,
                cursor: submitting || !text.trim() ? "default" : "pointer",
                background: "transparent", border: `1px solid ${C.amber}`, color: C.amber,
                opacity: submitting || !text.trim() ? 0.5 : 1, whiteSpace: "nowrap" }}
            >
              {submitting ? "…" : "+ Annotate"}
            </button>
          </div>
          {error && <div style={{ fontSize: 10, color: "#EF4444", marginTop: 6 }}>{error}</div>}
        </>
      )}
    </div>
  );
}
