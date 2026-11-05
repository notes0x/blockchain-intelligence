import { useState, useEffect, useRef } from "react";
import CopyAddress from "./CopyAddress.jsx";
import { FolderIcon } from "./Icons.jsx";
// NEW: ActiveCase — "Set active" affordance on the case list + detail view
import { useActiveCase } from "../ActiveCaseContext.jsx";
import { abbrevAddr } from "./graph/formatters.js";
import ScoreCard from "./ScoreCard.jsx";

const PRIORITY_COLOR = {
  CRITICAL: { bg: "rgba(229,57,53,0.15)",  color: "#ef9a9a", border: "rgba(229,57,53,0.4)" },
  HIGH:     { bg: "rgba(229,57,53,0.1)",   color: "#ef9a9a", border: "rgba(229,57,53,0.3)" },
  ELEVATED: { bg: "rgba(249,115,22,0.1)",  color: "#ffcc80", border: "rgba(249,115,22,0.3)" },
  REVIEW:   { bg: "rgba(234,179,8,0.1)",   color: "#fff176", border: "rgba(234,179,8,0.3)"  },
  LOW:      { bg: "rgba(16,185,129,0.08)", color: "#80cbc4", border: "rgba(16,185,129,0.3)" },
};

const PRIORITIES = ["CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"];
const STATUSES   = ["open", "awaiting_action", "closed"];
const CHAINS     = ["ethereum", "arbitrum", "polygon", "base", "optimism", "bsc", "avalanche"];
const M = { fontFamily: "var(--font-mono)" };
const actionButtonStyle = {
  ...M, color: "var(--accent-amber)", background: "rgba(232,152,32,0.08)",
  border: "1px solid rgba(232,152,32,0.3)", borderRadius: "2px", cursor: "pointer",
};

function Badge({ priority, onClick }) {
  const c = PRIORITY_COLOR[priority] || PRIORITY_COLOR.REVIEW;
  return (
    <span onClick={onClick} title={onClick ? "Click to cycle priority" : undefined}
      style={{ ...M, background: c.bg, color: c.color, border: `1px solid ${c.border}`,
        borderRadius: "2px", padding: "1px 5px", fontSize: "0.60rem", letterSpacing: "0.06em",
        cursor: onClick ? "pointer" : "default", userSelect: "none", flexShrink: 0 }}>
      {priority}
    </span>
  );
}

function MetaCell({ label, children }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
      <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)", letterSpacing: "0.08em" }}>{label}</span>
      {children}
    </div>
  );
}

function StatCell({ label, val }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1px" }}>
      <span style={{ ...M, fontSize: "0.55rem", color: "var(--text-dim)", letterSpacing: "0.06em" }}>{label}</span>
      <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-secondary)" }}>{val}</span>
    </div>
  );
}

// NEW: CaseArtifacts — a small header row shared by every artifact card:
// a colored, distinguishing type tag on the left, timestamp on the right.
const ARTIFACT_TAG = {
  note:          { icon: "📝", label: "NOTE",          color: "#00BCD4" },
  address_label: { icon: "🏷",  label: "ADDRESS LABEL", color: "#60A5FA" },
  signal:        { icon: "⚡",  label: "SIGNAL",        color: "#F97316" },
  web_evidence:  { icon: "↗",  label: "PUBLIC SOURCE", color: "#A78BFA" },
  monitor_alert: { icon: "◉",  label: "MONITOR ALERT", color: "var(--accent-red)" },
  triage_result: { icon: "✓",  label: "TRIAGE RESULT", color: "var(--accent-amber)" },
  investigation_result: { icon: "⌕", label: "INVESTIGATION", color: "var(--accent-cyan)" },
};

function ArtifactCardHeader({ artifactType, createdAt, right }) {
  const tag = ARTIFACT_TAG[artifactType];
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}>
      <span style={{ ...M, fontSize: "0.60rem", color: tag?.color ?? "var(--text-secondary)",
        fontWeight: 700, letterSpacing: "0.06em" }}>
        {tag ? `${tag.icon} ${tag.label}` : artifactType}
      </span>
      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexShrink: 0 }}>
        {right}
        <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)" }}>
          {createdAt ? new Date(createdAt).toLocaleString() : ""}
        </span>
      </div>
    </div>
  );
}

const artifactCardStyle = {
  background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
  borderRadius: "2px", padding: "10px 12px",
  display: "flex", flexDirection: "column", gap: "8px",
};

// NEW: CaseArtifacts — free-text note attached directly to the case.
function NoteArtifact({ art }) {
  const p = art.payload || {};
  return (
    <div style={artifactCardStyle}>
      <ArtifactCardHeader artifactType="note" createdAt={art.created_at} />
      <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-primary)", lineHeight: 1.5, whiteSpace: "pre-wrap" }}>
        {p.text || "—"}
      </div>
    </div>
  );
}

// NEW: CaseArtifacts — a self-contained snapshot of an address label
// (ref_id = the labelled address; payload = label/category/confidence at
// the time it was attached, independent of the live DB row).
function AddressLabelArtifact({ art, onInvestigate }) {
  const p = art.payload || {};
  const confPct = typeof p.confidence === "number" ? Math.round(p.confidence * 100) : null;
  return (
    <div style={artifactCardStyle}>
      <ArtifactCardHeader artifactType="address_label" createdAt={art.created_at} />
      {art.ref_id && (
        <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
          <CopyAddress address={art.ref_id} showFull />
          <button
            onClick={() => onInvestigate?.(art.ref_id, p.chain || p.seed_chain || null)}
            style={{ ...actionButtonStyle, fontSize: "0.58rem", padding: "4px 8px" }}
          >
            OPEN WALLET
          </button>
        </div>
      )}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "14px", alignItems: "center" }}>
        <StatCell label="LABEL" val={p.label || "—"} />
        {p.category && <StatCell label="CATEGORY" val={p.category} />}
        {confPct != null && <StatCell label="CONFIDENCE" val={`${confPct}%`} />}
      </div>
    </div>
  );
}

// NEW: CaseArtifacts — a self-contained snapshot of a signal (ref_id = the
// signal reference, e.g. tx_hash or numeric id; payload = the signal's
// fields at attach time, so the case stays intact if the live signal changes).
function SignalArtifact({ art, onInvestigate }) {
  const p = art.payload || {};
  return (
    <div style={artifactCardStyle}>
      <ArtifactCardHeader artifactType="signal" createdAt={art.created_at} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: "14px" }}>
        {p.pattern_type && <StatCell label="PATTERN" val={p.pattern_type} />}
        {p.score != null && <StatCell label="SCORE" val={p.score} />}
        {p.amount != null && <StatCell label="AMOUNT" val={`${p.amount} ETH`} />}
        {p.severity && <StatCell label="SEVERITY" val={p.severity} />}
        {art.ref_id && <StatCell label="REF" val={abbrevAddr(art.ref_id)} />}
      </div>
      {p.address && p.chain && (
        <button onClick={() => onInvestigate?.(p.address, p.chain)}
          style={{ ...actionButtonStyle, alignSelf: "flex-start", fontSize: "0.60rem", padding: "4px 8px" }}>
          OPEN INVESTIGATION
        </button>
      )}
    </div>
  );
}

function WorkflowArtifact({ art, onInvestigate }) {
  const [showSavedResult, setShowSavedResult] = useState(false);
  const p = art.payload || {};
  const title = (art.artifact_type || "").replace(/_/g, " ");
  const isInvestigation = art.artifact_type === "investigation_result";
  return (
    <div style={artifactCardStyle}>
      <ArtifactCardHeader artifactType={art.artifact_type} createdAt={art.created_at} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: "14px" }}>
        {p.chain && <StatCell label="CHAIN" val={p.chain} />}
        {p.address && <StatCell label="ADDRESS" val={abbrevAddr(p.address)} />}
        {p.alert_type && <StatCell label="ALERT" val={p.alert_type} />}
        {p.priority && <StatCell label="PRIORITY" val={p.priority} />}
        {p.score != null && <StatCell label="SCORE" val={p.score} />}
      </div>
      <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
        {isInvestigation && (
          <button onClick={() => setShowSavedResult(value => !value)}
            style={{ ...actionButtonStyle, fontSize: "0.60rem", padding: "4px 8px" }}>
            {showSavedResult ? "HIDE SAVED RESULT" : "VIEW SAVED RESULT"}
          </button>
        )}
        {p.address && (
          <button onClick={() => onInvestigate?.(p.address, p.chain || null)}
            style={{ ...actionButtonStyle, fontSize: "0.60rem", padding: "4px 8px" }}>
            {isInvestigation ? "RUN NEW INVESTIGATION" : `OPEN ${title.toUpperCase()} WALLET`}
          </button>
        )}
      </div>
      {isInvestigation && showSavedResult && (
        <div style={{ borderTop: "1px solid var(--border-dim)", paddingTop: "8px" }}>
          <ScoreCard
            lines={[]}
            streamDone
            address={p.address}
            chain={p.chain}
            resultSnapshot={p}
            showAddToCase={false}
          />
        </div>
      )}
    </div>
  );
}

function WebEvidenceArtifact({ art }) {
  const p = art.payload || {};
  const sourceType = p.source_type?.label || "Unclassified";
  const relevance = p.relevance?.label || "Contextual / unverified";
  return (
    <div style={artifactCardStyle}>
      <ArtifactCardHeader artifactType="web_evidence" createdAt={art.created_at} />
      <a href={p.source_url} target="_blank" rel="noreferrer"
        style={{ ...M, fontSize: "0.68rem", color: "var(--text-primary)", lineHeight: 1.4 }}>
        {p.title || p.source_url}
      </a>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "14px" }}>
        <StatCell label="SOURCE TYPE" val={sourceType} />
        <StatCell label="RELEVANCE" val={relevance} />
        <StatCell label="CLAIM STATUS" val={p.claim_status || "reported"} />
        {p.published_at && <StatCell label="PUBLISHED" val={p.published_at} />}
      </div>
      {p.relevance?.reason && (
        <div style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)" }}>
          {p.relevance.reason}
        </div>
      )}
      {p.snippet && (
        <div style={{ ...M, fontSize: "0.63rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
          {p.snippet}
        </div>
      )}
      {p.evidence_id && (
        <div style={{ ...M, fontSize: "0.56rem", color: "var(--text-dim)" }}>
          Evidence ID: {p.evidence_id}
        </div>
      )}
    </div>
  );
}

// NEW: CaseTimeline — timeline entries that are not plain artifact cards.
const TIMELINE_TAG = {
  ...ARTIFACT_TAG,
  trace_snapshot: { icon: "🔗", label: "TRACE SNAPSHOT", color: "#22C55E" },
  case_opened:    { icon: "📂", label: "CASE OPENED",    color: "var(--accent-amber)" },
  case_updated:   { icon: "✎",  label: "CASE UPDATED",   color: "var(--text-secondary)" },
  case_created:   { icon: "＋",  label: "CASE CREATED",   color: "var(--accent-amber)" },
  case_metadata_updated: { icon: "✎", label: "CASE EDITED", color: "var(--text-secondary)" },
  case_archived:  { icon: "▣",  label: "CASE ARCHIVED",  color: "var(--text-dim)" },
  case_restored:  { icon: "↺",  label: "CASE RESTORED",  color: "var(--accent-green)" },
};

function timelineTagFor(event) {
  const key = event.type === "artifact_added" ? event.artifact_type : event.type;
  return TIMELINE_TAG[key] || { icon: "•", label: (key || "").replace(/_/g, " ").toUpperCase(), color: "var(--text-secondary)" };
}

// NEW: CaseTimeline — vertical, chronological "what happened, when" for one case.
function CaseTimeline({ caseId }) {
  const [events, setEvents] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!caseId) { setEvents([]); setLoaded(true); return; }
    let cancelled = false;
    setLoaded(false);
    setError("");
    fetch(`/api/cases/${caseId}/timeline`)
      .then(async (r) => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Could not load case activity");
        return data;
      })
      .then((d) => { if (!cancelled) setEvents(d.events || []); })
      .catch((e) => {
        if (!cancelled) {
          setEvents([]);
          setError(e.message || "Could not load case activity");
        }
      })
      .finally(() => { if (!cancelled) setLoaded(true); });
    return () => { cancelled = true; };
  }, [caseId]);

  if (!loaded) {
    return <div style={{ ...M, fontSize: "0.63rem", color: "var(--text-dim)" }}>Loading activity…</div>;
  }
  if (error) {
    return <div role="alert" style={{ ...M, fontSize: "0.63rem", color: "var(--accent-red, #e53935)" }}>{error}</div>;
  }
  if (events.length === 0) {
    return <div style={{ ...M, fontSize: "0.63rem", color: "var(--text-dim)" }}>No activity recorded.</div>;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      {events.map((ev, i) => {
        const tag = timelineTagFor(ev);
        const isLast = i === events.length - 1;
        return (
          <div key={i} style={{ display: "flex", gap: "10px" }}>
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: "14px", flexShrink: 0 }}>
              <span style={{ width: "8px", height: "8px", borderRadius: "50%", background: tag.color, flexShrink: 0, marginTop: "4px" }} />
              {!isLast && <span style={{ flex: 1, width: "1px", background: "var(--border-dim)", minHeight: "16px" }} />}
            </div>
            <div style={{ paddingBottom: "12px", flex: 1, minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <span style={{ ...M, fontSize: "0.58rem", fontWeight: 700, letterSpacing: "0.05em", color: tag.color }}>
                  {tag.icon} {tag.label}
                </span>
                <span style={{ ...M, fontSize: "0.56rem", color: "var(--text-dim)" }}>
                  {ev.timestamp ? new Date(ev.timestamp).toLocaleString() : ""}
                </span>
              </div>
              <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-primary)", marginTop: "3px" }}>
                {ev.summary}
              </div>
              {ev.actor && (
                <div style={{ ...M, fontSize: "0.54rem", color: "var(--text-dim)", marginTop: "2px" }}>
                  by {ev.actor}
                </div>
              )}
              {Object.entries(ev.details?.changes || {}).map(([field, change]) => (
                <div key={field} style={{ ...M, fontSize: "0.56rem", color: "var(--text-secondary)", marginTop: "2px" }}>
                  {field.replace(/_/g, " ")}: {String(change.before ?? "—").slice(0, 160)}
                  {" → "}
                  {String(change.after ?? "—").slice(0, 160)}
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function CasesTab({ onReopenTrace, onInvestigate, preselectCaseId = null, onCaseIdConsumed }) {
  const { activeCaseId, setActiveCase, clearActiveCase } = useActiveCase();
  const [cases, setCases]             = useState([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError]     = useState("");
  const [selectedId, setSelectedId]   = useState(null);
  const [showArchived, setShowArchived] = useState(false);
  const [showNewForm, setShowNewForm] = useState(false);
  const [newCaseDraft, setNewCaseDraft] = useState({
    title: "", description: "", seed_address: "", seed_chain: "ethereum",
    priority: "REVIEW", notes: "",
  });
  const [creating, setCreating]       = useState(false);
  const [createError, setCreateError] = useState("");
  const [caseDetail, setCaseDetail]   = useState(null);
  const [artifacts, setArtifacts]     = useState([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [caseActionError, setCaseActionError] = useState("");
  const [metadataDraft, setMetadataDraft] = useState(null);
  const [metadataSaving, setMetadataSaving] = useState(false);
  const [notesDraft, setNotesDraft]   = useState("");
  const [notesSaved, setNotesSaved]   = useState(false);
  const [notesError, setNotesError]   = useState("");
  const notesOrigRef = useRef("");
  const selectionRequestRef = useRef(0);
  // NEW: CaseArtifacts — inline "attach a note" affordance
  const [newNoteText, setNewNoteText] = useState("");
  const [addingNote, setAddingNote]   = useState(false);
  const [addNoteError, setAddNoteError] = useState(null);

  function fetchCases(archived = showArchived) {
    setListLoading(true);
    setListError("");
    fetch(`/api/cases?archived=${archived}`)
      .then(async r => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Could not load cases");
        return data;
      })
      .then(d => setCases(d.cases ?? []))
      .catch(e => { setCases([]); setListError(e.message || "Could not load cases"); })
      .finally(() => setListLoading(false));
  }
  useEffect(() => { fetchCases(showArchived); }, [showArchived]);

  // NEW: ConnectedCases — arrival via "#cases/<id>" (a click in
  // ConnectedCasesSection). One-shot: select it, then tell App.jsx it's
  // been consumed, mirroring prefilledAddress/consumePrefill elsewhere.
  useEffect(() => {
    if (!preselectCaseId) return;
    selectCase(Number(preselectCaseId));
    onCaseIdConsumed?.();
  }, [preselectCaseId]); // eslint-disable-line react-hooks/exhaustive-deps

  function selectCase(id) {
    const requestId = ++selectionRequestRef.current;
    setSelectedId(id); setDetailLoading(true);
    setCaseDetail(null); setArtifacts([]); setMetadataDraft(null); setNotesSaved(false);
    setDetailError(""); setCaseActionError(""); setNotesError("");
    setNewNoteText(""); setAddNoteError(null); // NEW: CaseArtifacts — reset the note composer per case
    Promise.all([
      fetch(`/api/cases/${id}`).then(async r => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Could not load case details");
        return data;
      }),
      fetch(`/api/cases/${id}/artifacts`).then(async r => {
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Could not load case artifacts");
        return data;
      }),
    ]).then(([det, arts]) => {
      if (requestId !== selectionRequestRef.current) return;
      setCaseDetail(det);
      setMetadataDraft({
        title: det.title ?? "",
        description: det.description ?? "",
        seed_address: det.seed_address ?? "",
        seed_chain: det.seed_chain ?? "",
        priority: det.priority ?? "REVIEW",
        status: det.status ?? "open",
      });
      setNotesDraft(det.notes ?? "");
      notesOrigRef.current = det.notes ?? "";
      setArtifacts(arts.artifacts ?? []);
      // NEW: ActiveCase — opening a case is a stronger, more common signal
      // of "this is what I'm working on" than the separate pin toggle; the
      // analyst expects the header to reflect whatever case they just
      // opened, not require a second explicit "set active" click.
      if (!det.archived_at) setActiveCase(id, det.title ?? null);
    }).catch(e => {
      if (requestId !== selectionRequestRef.current) return;
      setCaseDetail(null);
      setDetailError(e.message || "Could not load case");
    }).finally(() => {
      if (requestId === selectionRequestRef.current) setDetailLoading(false);
    });
  }

  async function createCase() {
    if (!newCaseDraft.title.trim()) return;
    setCreating(true);
    setCreateError("");
    try {
      const r = await fetch("/api/cases", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...newCaseDraft,
          title: newCaseDraft.title.trim(),
          seed_address: newCaseDraft.seed_address.trim() || null,
          seed_chain: newCaseDraft.seed_address.trim() ? newCaseDraft.seed_chain : null,
        }),
      });
      const c = await r.json();
      if (!r.ok) throw new Error(c.error || "Could not create case");
      setNewCaseDraft({
        title: "", description: "", seed_address: "", seed_chain: "ethereum",
        priority: "REVIEW", notes: "",
      });
      setShowNewForm(false);
      fetchCases();
      if (c.id) selectCase(c.id);
    } catch (e) {
      setCreateError(e.message || "Could not create case");
    } finally { setCreating(false); }
  }

  async function patchCase(fields) {
    if (!selectedId || caseDetail?.archived_at) return null;
    try {
      const r   = await fetch(`/api/cases/${selectedId}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(fields),
      });
      const upd = await r.json();
      if (!r.ok) throw new Error(upd.error || "Could not update case");
      setCaseDetail(upd);
      setMetadataDraft(prev => prev ? { ...prev, ...upd } : prev);
      setCases(prev => prev.map(c => c.id === selectedId ? { ...c, ...upd } : c));
      return upd;
    } catch (e) {
      setCaseActionError(e.message || "Could not update case");
      return null;
    }
  }

  async function saveMetadata() {
    if (!metadataDraft || metadataSaving || caseDetail?.archived_at) return;
    setMetadataSaving(true);
    setCaseActionError("");
    const updated = await patchCase({
      ...metadataDraft,
      title: metadataDraft.title.trim(),
      description: metadataDraft.description.trim() || null,
      seed_address: metadataDraft.seed_address.trim() || null,
      seed_chain: metadataDraft.seed_address.trim() ? metadataDraft.seed_chain || null : null,
    });
    setMetadataSaving(false);
    if (updated) fetchCases();
  }

  async function changeArchiveState(archive) {
    if (!caseDetail) return;
    setCaseActionError("");
    try {
      const endpoint = archive ? "archive" : "restore";
      const r = await fetch(`/api/cases/${selectedId}/${endpoint}`, { method: "POST" });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || `Could not ${endpoint} case`);
      setCaseDetail(data);
      fetchCases(showArchived);
      if (archive) {
        if (selectedId === activeCaseId) clearActiveCase();
        setSelectedId(null);
        setCaseDetail(null);
        setArtifacts([]);
        setMetadataDraft(null);
      } else {
        setMetadataDraft({
          title: data.title ?? "",
          description: data.description ?? "",
          seed_address: data.seed_address ?? "",
          seed_chain: data.seed_chain ?? "",
          priority: data.priority ?? "REVIEW",
          status: data.status ?? "open",
        });
      }
    } catch (e) {
      setCaseActionError(e.message || "Could not update archive status");
    }
  }

  async function saveNotes() {
    if (notesDraft === notesOrigRef.current || caseDetail?.archived_at) return;
    setNotesError("");
    const updated = await patchCase({ notes: notesDraft });
    if (!updated) {
      setNotesError("Notes were not saved. Please retry.");
      return;
    }
    notesOrigRef.current = updated.notes ?? "";
    setNotesSaved(true);
    setTimeout(() => setNotesSaved(false), 1500);
  }

  // NEW: CaseArtifacts — attach a `note` artifact (distinct from the single
  // free-text `notes` field on the case itself: this is a timestamped,
  // append-only entry in the artifact timeline, same as a signal/label/
  // trace snapshot would be).
  async function addNoteArtifact() {
    const text = newNoteText.trim();
    if (!text || !selectedId) return;
    setAddingNote(true);
    setAddNoteError(null);
    try {
      const r = await fetch(`/api/cases/${selectedId}/artifacts`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ artifact_type: "note", payload: { text } }),
      });
      const created = await r.json();
      if (!r.ok) { setAddNoteError(created.error || "Failed to add note"); return; }
      setArtifacts(prev => [created, ...prev]);
      setNewNoteText("");
    } catch {
      setAddNoteError("Failed to add note");
    } finally {
      setAddingNote(false);
    }
  }

  // NEW: ActiveCase — toggle this case as the one shown in the header and
  // defaulted to by the annotation editor / trace save-to-case.
  function toggleActive(c) {
    if (c.id === activeCaseId) clearActiveCase();
    else setActiveCase(c.id, c.title);
  }

  const closed = caseDetail?.status === "closed";
  const btnBase = { ...M, background: "none", border: "none", cursor: "pointer" };
  const amberBtn = { ...M, color: "var(--accent-amber)", background: "rgba(232,152,32,0.08)",
    border: "1px solid rgba(232,152,32,0.3)", borderRadius: "2px", cursor: "pointer" };

  return (
    <div style={{ display: "flex", height: "100%", overflow: "hidden" }}>

      {/* ── Left panel ─────────────────────────────────────────────── */}
      <div style={{ width: "280px", flexShrink: 0, borderRight: "1px solid var(--border-normal)",
        display: "flex", flexDirection: "column", overflow: "hidden", background: "var(--bg-card)" }}>
        <div style={{ padding: "10px 12px", borderBottom: "1px solid var(--border-dim)", flexShrink: 0 }}>
          {!showNewForm ? (
            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              {!showArchived && (
                <button onClick={() => { setCreateError(""); setShowNewForm(true); }}
                  style={{ ...amberBtn, width: "100%", fontSize: "0.65rem", letterSpacing: "0.08em", padding: "6px 10px" }}>
                  ＋ NEW CASE
                </button>
              )}
              <button onClick={() => {
                selectionRequestRef.current += 1;
                setSelectedId(null);
                setCaseDetail(null);
                setArtifacts([]);
                setShowArchived(value => !value);
              }}
                style={{ ...btnBase, width: "100%", fontSize: "0.58rem", color: "var(--text-secondary)",
                  border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "5px" }}>
                {showArchived ? "← SHOW ACTIVE CASES" : "VIEW ARCHIVED CASES"}
              </button>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              <input autoFocus value={newCaseDraft.title}
                onChange={e => setNewCaseDraft(prev => ({ ...prev, title: e.target.value }))}
                placeholder="Case title…" aria-label="Case title"
                style={{ ...M, fontSize: "0.65rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px",
                  padding: "5px 8px", color: "var(--text-primary)", outline: "none",
                  width: "100%", boxSizing: "border-box" }} />
              <textarea value={newCaseDraft.description}
                onChange={e => setNewCaseDraft(prev => ({ ...prev, description: e.target.value }))}
                placeholder="Description (optional)" aria-label="Case description" rows={2}
                style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px",
                  padding: "5px 8px", color: "var(--text-primary)", outline: "none", resize: "vertical" }} />
              <input value={newCaseDraft.seed_address}
                onChange={e => setNewCaseDraft(prev => ({ ...prev, seed_address: e.target.value }))}
                placeholder="Seed address (optional)" aria-label="Seed address"
                style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px",
                  padding: "5px 8px", color: "var(--text-primary)", outline: "none" }} />
              {newCaseDraft.seed_address.trim() && (
                <select value={newCaseDraft.seed_chain}
                  onChange={e => setNewCaseDraft(prev => ({ ...prev, seed_chain: e.target.value }))}
                  aria-label="Seed chain"
                  style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                    border: "1px solid var(--border-normal)", borderRadius: "2px",
                    padding: "5px 8px", color: "var(--text-primary)" }}>
                  {CHAINS.map(chain => <option key={chain} value={chain}>{chain}</option>)}
                </select>
              )}
              <select value={newCaseDraft.priority}
                onChange={e => setNewCaseDraft(prev => ({ ...prev, priority: e.target.value }))}
                aria-label="Case priority"
                style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px",
                  padding: "5px 8px", color: "var(--text-primary)" }}>
                {PRIORITIES.map(priority => <option key={priority} value={priority}>{priority}</option>)}
              </select>
              <textarea value={newCaseDraft.notes}
                onChange={e => setNewCaseDraft(prev => ({ ...prev, notes: e.target.value }))}
                placeholder="Notes (optional)" aria-label="Case notes" rows={2}
                style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px",
                  padding: "5px 8px", color: "var(--text-primary)", outline: "none", resize: "vertical" }} />
              {createError && <div role="alert" style={{ ...M, fontSize: "0.58rem", color: "var(--accent-red, #e53935)" }}>{createError}</div>}
              <div style={{ display: "flex", gap: "6px" }}>
                <button onClick={createCase} disabled={creating || !newCaseDraft.title.trim()}
                  style={{ ...amberBtn, flex: 1, fontSize: "0.60rem", letterSpacing: "0.06em", padding: "4px" }}>
                  {creating ? "…" : "CREATE"}
                </button>
                <button onClick={() => { setShowNewForm(false); setCreateError(""); }}
                  style={{ ...btnBase, fontSize: "0.60rem", color: "var(--text-dim)",
                    border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "4px 8px" }}>
                  ✕
                </button>
              </div>
            </div>
          )}
        </div>

        <div style={{ flex: 1, overflowY: "auto" }}>
          {listLoading ? (
            <div style={{ ...M, padding: "16px 12px", fontSize: "0.65rem", color: "var(--text-dim)" }}>Loading…</div>
          ) : listError ? (
            <div role="alert" style={{ ...M, padding: "16px 12px", fontSize: "0.62rem", color: "var(--accent-red, #e53935)" }}>
              {listError}
            </div>
          ) : cases.length === 0 ? (
            <div style={{ ...M, padding: "24px 12px", fontSize: "0.65rem", color: "var(--text-dim)", lineHeight: 1.6 }}>
              {showArchived ? "No archived cases." : "No cases yet. Save a trace from the Trace tab to create one."}
            </div>
          ) : cases.map(c => {
            const active = c.id === selectedId;
            const isClosed = c.status === "closed";
            return (
              <button key={c.id} onClick={() => selectCase(c.id)} style={{
                width: "100%", background: active ? "var(--bg-elevated)" : "transparent",
                borderTop: "none", borderRight: "none",
                borderBottom: "1px solid var(--border-dim)",
                borderLeft: active ? "2px solid var(--accent-amber)" : "2px solid transparent",
                padding: "8px 10px", textAlign: "left", cursor: "pointer",
                display: "flex", flexDirection: "column", gap: "4px",
              }}>
                <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-primary)",
                  overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                  textDecoration: isClosed ? "line-through" : "none", opacity: isClosed ? 0.55 : 1 }}>
                  {c.title}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
                  {c.seed_address && <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)" }}>{abbrevAddr(c.seed_address)}</span>}
                  {c.priority && <Badge priority={c.priority} />}
                  {c.status && c.status !== "open" && <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)" }}>{c.status.replace("_", " ")}</span>}
                  {/* NEW: ActiveCase — star toggle. A <span> (not a nested
                      <button>) since the whole row is already a button. */}
                  <span
                    onClick={(e) => { e.stopPropagation(); toggleActive(c); }}
                    title={c.id === activeCaseId ? "Clear active case" : "Set as active case"}
                    style={{ ...M, fontSize: "0.68rem", marginLeft: "auto", cursor: "pointer",
                      color: c.id === activeCaseId ? "var(--accent-amber)" : "var(--text-dim)" }}
                  >
                    {c.id === activeCaseId ? "★" : "☆"}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* ── Right panel ────────────────────────────────────────────── */}
      <div style={{ flex: 1, overflowY: "auto", padding: "20px 24px" }}>
        {!selectedId ? (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center",
            justifyContent: "center", height: "100%", gap: "12px", color: "var(--text-dim)" }}>
            <FolderIcon size={28} />
            <span style={{ ...M, fontSize: "0.65rem" }}>Select a case to view details</span>
          </div>
        ) : detailLoading ? (
          <div style={{ ...M, fontSize: "0.65rem", color: "var(--text-dim)" }}>Loading…</div>
        ) : detailError ? (
          <div role="alert" style={{ ...M, fontSize: "0.65rem", color: "var(--accent-red, #e53935)" }}>{detailError}</div>
        ) : caseDetail ? (
          <div style={{ opacity: closed ? 0.85 : 1, display: "flex", flexDirection: "column", gap: "18px", maxWidth: "720px" }}>

            {/* Header */}
            <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
              <h2 style={{ ...M, fontSize: "0.85rem", fontWeight: 600, margin: 0, color: "var(--text-primary)" }}>
                {caseDetail.title}
              </h2>
              <Badge priority={caseDetail.priority} />
              <span style={{ ...M, fontSize: "0.60rem", letterSpacing: "0.06em",
                color: "var(--text-secondary)", background: "var(--bg-elevated)",
                border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "2px 6px" }}>
                {(caseDetail.status ?? "open").replace("_", " ").toUpperCase()}
              </span>
              {caseDetail.archived_at && (
                <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)" }}>ARCHIVED</span>
              )}
              {/* NEW: ActiveCase — set/clear this case as the active one */}
              {!caseDetail.archived_at && <button onClick={() => toggleActive(caseDetail)}
                style={{ ...M, fontSize: "0.60rem", letterSpacing: "0.06em", fontWeight: 700,
                  color: caseDetail.id === activeCaseId ? "var(--accent-amber)" : "var(--text-secondary)",
                  background: caseDetail.id === activeCaseId ? "rgba(232,152,32,0.08)" : "transparent",
                  border: `1px solid ${caseDetail.id === activeCaseId ? "rgba(232,152,32,0.4)" : "var(--border-normal)"}`,
                  borderRadius: "2px", padding: "3px 8px", cursor: "pointer" }}>
                {caseDetail.id === activeCaseId ? "★ ACTIVE CASE" : "☆ SET ACTIVE"}
              </button>}
              {caseDetail.archived_at ? (
                <button onClick={() => changeArchiveState(false)}
                  style={{ ...amberBtn, fontSize: "0.60rem", padding: "4px 8px" }}>
                  RESTORE CASE
                </button>
              ) : (
                <button onClick={() => {
                  if (window.confirm("Archive this case? Its artifacts and history will be kept and the case can be restored.")) {
                    changeArchiveState(true);
                  }
                }} style={{ ...btnBase, fontSize: "0.60rem", color: "var(--text-secondary)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px", padding: "4px 8px" }}>
                  ARCHIVE CASE
                </button>
              )}
            </div>

            {caseActionError && (
              <div role="alert" style={{ ...M, fontSize: "0.62rem", color: "var(--accent-red, #e53935)" }}>{caseActionError}</div>
            )}

            {/* Case details are edited explicitly so changes can be reviewed and saved together. */}
            <div style={{ display: "flex", flexDirection: "column", gap: "8px",
              borderTop: "1px solid var(--border-dim)", paddingTop: "12px" }}>
              <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.08em" }}>
                CASE DETAILS {caseDetail.archived_at ? "· READ ONLY" : ""}
              </span>
              <input aria-label="Case title" value={metadataDraft?.title ?? ""}
                disabled={!!caseDetail.archived_at}
                onChange={e => setMetadataDraft(prev => ({ ...prev, title: e.target.value }))}
                placeholder="Case title"
                style={{ ...M, fontSize: "0.65rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "7px 9px",
                  color: "var(--text-primary)", outline: "none" }} />
              <textarea aria-label="Case description" value={metadataDraft?.description ?? ""}
                disabled={!!caseDetail.archived_at}
                onChange={e => setMetadataDraft(prev => ({ ...prev, description: e.target.value }))}
                placeholder="Description" rows={3}
                style={{ ...M, fontSize: "0.65rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "7px 9px",
                  color: "var(--text-primary)", outline: "none", resize: "vertical" }} />
              <input aria-label="Seed address" value={metadataDraft?.seed_address ?? ""}
                disabled={!!caseDetail.archived_at}
                onChange={e => setMetadataDraft(prev => ({ ...prev, seed_address: e.target.value }))}
                placeholder="Seed address"
                style={{ ...M, fontSize: "0.65rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "7px 9px",
                  color: "var(--text-primary)", outline: "none" }} />
              {!!metadataDraft?.seed_address?.trim() && (
                <select aria-label="Seed chain" value={metadataDraft.seed_chain || ""}
                  disabled={!!caseDetail.archived_at}
                  onChange={e => setMetadataDraft(prev => ({ ...prev, seed_chain: e.target.value }))}
                  style={{ ...M, fontSize: "0.65rem", background: "var(--bg-elevated)",
                    border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "7px 9px",
                    color: "var(--text-primary)" }}>
                  <option value="">Select seed chain</option>
                  {CHAINS.map(chain => <option key={chain} value={chain}>{chain}</option>)}
                </select>
              )}
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <select aria-label="Case priority" value={metadataDraft?.priority ?? "REVIEW"}
                  disabled={!!caseDetail.archived_at}
                  onChange={e => setMetadataDraft(prev => ({ ...prev, priority: e.target.value }))}
                  style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                    border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "6px 8px",
                    color: "var(--text-primary)" }}>
                  {PRIORITIES.map(priority => <option key={priority} value={priority}>{priority}</option>)}
                </select>
                <select aria-label="Case status" value={metadataDraft?.status ?? "open"}
                  disabled={!!caseDetail.archived_at}
                  onChange={e => setMetadataDraft(prev => ({ ...prev, status: e.target.value }))}
                  style={{ ...M, fontSize: "0.62rem", background: "var(--bg-elevated)",
                    border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "6px 8px",
                    color: "var(--text-primary)" }}>
                  {STATUSES.map(status => <option key={status} value={status}>{status.replace("_", " ")}</option>)}
                </select>
                {!caseDetail.archived_at && (
                  <button onClick={saveMetadata} disabled={metadataSaving || !metadataDraft?.title?.trim()}
                    style={{ ...amberBtn, fontSize: "0.60rem", padding: "5px 10px",
                      opacity: metadataSaving || !metadataDraft?.title?.trim() ? 0.6 : 1 }}>
                    {metadataSaving ? "SAVING…" : "SAVE DETAILS"}
                  </button>
                )}
              </div>
              {caseDetail.seed_address && (
                <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                  <CopyAddress address={caseDetail.seed_address} showFull />
                  <button onClick={() => onInvestigate?.(caseDetail.seed_address, caseDetail.seed_chain || null)}
                    style={{ ...actionButtonStyle, fontSize: "0.58rem", padding: "4px 8px" }}>
                    OPEN WALLET
                  </button>
                  {caseDetail.seed_chain && <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)" }}>{caseDetail.seed_chain}</span>}
                </div>
              )}
              <MetaCell label="CREATED">
                <span style={{ ...M, fontSize: "0.63rem", color: "var(--text-secondary)" }}>
                  {caseDetail.created_at ? new Date(caseDetail.created_at).toLocaleDateString() : "—"}
                </span>
              </MetaCell>
              <MetaCell label="UPDATED">
                <span style={{ ...M, fontSize: "0.63rem", color: "var(--text-secondary)" }}>
                  {caseDetail.updated_at ? new Date(caseDetail.updated_at).toLocaleDateString() : "—"}
                </span>
              </MetaCell>
            </div>

            {/* Notes */}
            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.08em" }}>NOTES</span>
                {notesSaved && <span style={{ ...M, fontSize: "0.58rem", color: "var(--accent-green)" }}>Saved ✓</span>}
                {notesError && <span role="alert" style={{ ...M, fontSize: "0.58rem", color: "var(--accent-red, #e53935)" }}>{notesError}</span>}
              </div>
              <textarea value={notesDraft} onChange={e => setNotesDraft(e.target.value)}
                disabled={!!caseDetail.archived_at}
                onBlur={saveNotes} rows={4} placeholder="Add investigation notes…"
                style={{ ...M, fontSize: "0.65rem", lineHeight: 1.5, background: "var(--bg-elevated)",
                  border: "1px solid var(--border-dim)", borderRadius: "2px", padding: "8px 10px",
                  color: "var(--text-primary)", outline: "none", resize: "vertical",
                  width: "100%", boxSizing: "border-box", minHeight: "80px" }} />
            </div>

            {/* Artifacts */}
            <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
              <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.08em" }}>
                ARTIFACTS ({artifacts.length})
              </span>

              {/* NEW: CaseArtifacts — inline "attach a note" affordance. A
                  `note` artifact (timestamped, appended to the timeline
                  below) is distinct from the single free-text `notes` field
                  on the case above. Signal/label "add to case" from their
                  own surfaces (a signal row, a node's label) is a
                  recommended extension, not implemented this phase — see
                  report. */}
              {!caseDetail.archived_at && <div style={{ display: "flex", gap: "6px" }}>
                <input value={newNoteText} onChange={e => setNewNoteText(e.target.value)}
                  onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); addNoteArtifact(); } }}
                  placeholder="Add a note to this case…" disabled={addingNote}
                  style={{ ...M, fontSize: "0.63rem", flex: 1, background: "var(--bg-elevated)",
                    border: "1px solid var(--border-normal)", borderRadius: "2px",
                    padding: "6px 8px", color: "var(--text-primary)", outline: "none" }} />
                <button onClick={addNoteArtifact} disabled={addingNote || !newNoteText.trim()}
                  style={{ ...amberBtn, fontSize: "0.60rem", letterSpacing: "0.06em",
                    padding: "4px 10px", whiteSpace: "nowrap", flexShrink: 0,
                    opacity: (addingNote || !newNoteText.trim()) ? 0.5 : 1 }}>
                  {addingNote ? "…" : "＋ NOTE"}
                </button>
              </div>}
              {addNoteError && (
                <div style={{ ...M, fontSize: "0.60rem", color: "var(--accent-red, #e53935)" }}>{addNoteError}</div>
              )}

              {artifacts.length === 0 ? (
                <div style={{ ...M, fontSize: "0.63rem", color: "var(--text-dim)", padding: "4px 0" }}>No artifacts yet.</div>
              ) : artifacts.map((art, i) => {
                const p = art.payload || {};
                if (art.artifact_type === "trace_snapshot") return (
                  <div key={art.id ?? i} style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
                    borderRadius: "2px", padding: "10px 12px", display: "flex", flexDirection: "column", gap: "8px" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}>
                      <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
                        <span style={{ ...M, fontSize: "0.65rem", color: "var(--text-primary)", fontWeight: 600 }}>Trace snapshot</span>
                        <span style={{ ...M, fontSize: "0.58rem", color: "var(--text-dim)" }}>
                          {art.created_at ? new Date(art.created_at).toLocaleString() : ""}
                        </span>
                      </div>
                      <button onClick={() => onReopenTrace(p, art.id, selectedId)}
                        style={{ ...amberBtn, fontSize: "0.60rem", letterSpacing: "0.06em", padding: "4px 8px", whiteSpace: "nowrap", flexShrink: 0 }}>
                        ↩ REOPEN IN TRACE
                      </button>
                    </div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "14px" }}>
                      {[["SEED", p.address ? abbrevAddr(p.address) : null], ["DIR", p.direction ?? null],
                        ["DEPTH", p.depth != null ? String(p.depth) : null],
                        ["MIN ETH", p.minEth != null ? String(p.minEth) : null],
                        ["EDGES", p.edges != null ? String(p.edges.length) : null],
                        ["NODES", p.nodes != null ? String(p.nodes.length) : null],
                      ].filter(([, v]) => v !== null).map(([l, v]) => <StatCell key={l} label={l} val={v} />)}
                    </div>
                  </div>
                );
                // NEW: CaseArtifacts — note / address_label / signal, clearly
                // distinguished by ArtifactCardHeader's colored type tag.
                if (art.artifact_type === "note") return <NoteArtifact key={art.id ?? i} art={art} />;
                if (art.artifact_type === "address_label") return <AddressLabelArtifact key={art.id ?? i} art={art} onInvestigate={onInvestigate} />;
                if (art.artifact_type === "signal") return <SignalArtifact key={art.id ?? i} art={art} onInvestigate={onInvestigate} />;
                if (art.artifact_type === "web_evidence") return <WebEvidenceArtifact key={art.id ?? i} art={art} />;
                if (["monitor_alert", "triage_result", "investigation_result"].includes(art.artifact_type)) {
                  return <WorkflowArtifact key={art.id ?? i} art={art} onInvestigate={onInvestigate} />;
                }
                return (
                  <div key={art.id ?? i} style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
                    borderRadius: "2px", padding: "8px 12px", ...M, fontSize: "0.63rem", color: "var(--text-dim)" }}>
                    {art.artifact_type}{art.created_at ? ` — ${new Date(art.created_at).toLocaleString()}` : ""}
                  </div>
                );
              })}
            </div>

            {/* NEW: CaseTimeline — chronological "what happened, when" for
                this case. Explicitly labeled "Case Activity" (not just
                "Timeline") so it's never confused with the trace graph's
                transaction scrubber, which is a different tool entirely
                (that one scrubs through on-chain tx times within a loaded
                trace; this one is the investigation's own paper trail). */}
            <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
              <span style={{ ...M, fontSize: "0.60rem", color: "var(--text-dim)", letterSpacing: "0.08em" }}>
                CASE ACTIVITY
              </span>
              <CaseTimeline caseId={caseDetail.id} />
            </div>

          </div>
        ) : null}
      </div>
    </div>
  );
}
