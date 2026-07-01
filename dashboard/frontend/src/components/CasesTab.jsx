import { useState, useEffect, useRef } from "react";
import CopyAddress from "./CopyAddress.jsx";
import { FolderIcon } from "./Icons.jsx";

const PRIORITY_COLOR = {
  CRITICAL: { bg: "rgba(229,57,53,0.15)",  color: "#ef9a9a", border: "rgba(229,57,53,0.4)" },
  HIGH:     { bg: "rgba(229,57,53,0.1)",   color: "#ef9a9a", border: "rgba(229,57,53,0.3)" },
  ELEVATED: { bg: "rgba(249,115,22,0.1)",  color: "#ffcc80", border: "rgba(249,115,22,0.3)" },
  REVIEW:   { bg: "rgba(234,179,8,0.1)",   color: "#fff176", border: "rgba(234,179,8,0.3)"  },
  LOW:      { bg: "rgba(16,185,129,0.08)", color: "#80cbc4", border: "rgba(16,185,129,0.3)" },
};

const PRIORITIES = ["CRITICAL", "HIGH", "ELEVATED", "REVIEW", "LOW"];
const STATUSES   = ["open", "awaiting_action", "closed"];
const M = { fontFamily: "var(--font-mono)" };

function abbrevAddr(a) {
  return !a || a.length < 12 ? a : `${a.slice(0, 6)}···${a.slice(-4)}`;
}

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

export default function CasesTab({ onReopenTrace }) {
  const [cases, setCases]             = useState([]);
  const [listLoading, setListLoading] = useState(true);
  const [selectedId, setSelectedId]   = useState(null);
  const [showNewForm, setShowNewForm] = useState(false);
  const [newTitle, setNewTitle]       = useState("");
  const [creating, setCreating]       = useState(false);
  const [caseDetail, setCaseDetail]   = useState(null);
  const [artifacts, setArtifacts]     = useState([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [editingTitle, setEditingTitle]   = useState(false);
  const [titleDraft, setTitleDraft]   = useState("");
  const [notesDraft, setNotesDraft]   = useState("");
  const [notesSaved, setNotesSaved]   = useState(false);
  const notesOrigRef = useRef("");

  function fetchCases() {
    setListLoading(true);
    fetch("/api/cases")
      .then(r => r.json())
      .then(d => setCases(d.cases ?? []))
      .catch(() => {})
      .finally(() => setListLoading(false));
  }
  useEffect(() => { fetchCases(); }, []);

  function selectCase(id) {
    setSelectedId(id); setDetailLoading(true);
    setCaseDetail(null); setArtifacts([]); setEditingTitle(false); setNotesSaved(false);
    Promise.all([
      fetch(`/api/cases/${id}`).then(r => r.json()),
      fetch(`/api/cases/${id}/artifacts`).then(r => r.json()),
    ]).then(([det, arts]) => {
      setCaseDetail(det);
      setTitleDraft(det.title ?? "");
      setNotesDraft(det.notes ?? "");
      notesOrigRef.current = det.notes ?? "";
      setArtifacts(arts.artifacts ?? []);
    }).catch(() => {}).finally(() => setDetailLoading(false));
  }

  async function createCase() {
    if (!newTitle.trim()) return;
    setCreating(true);
    try {
      const r = await fetch("/api/cases", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: newTitle.trim() }),
      });
      const c = await r.json();
      setNewTitle(""); setShowNewForm(false);
      fetchCases();
      if (c.id) selectCase(c.id);
    } catch {} finally { setCreating(false); }
  }

  async function patchCase(fields) {
    if (!selectedId) return;
    try {
      const r   = await fetch(`/api/cases/${selectedId}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(fields),
      });
      const upd = await r.json();
      setCaseDetail(upd);
      setCases(prev => prev.map(c => c.id === selectedId ? { ...c, ...upd } : c));
    } catch {}
  }

  async function saveNotes() {
    if (notesDraft === notesOrigRef.current) return;
    await patchCase({ notes: notesDraft });
    notesOrigRef.current = notesDraft;
    setNotesSaved(true);
    setTimeout(() => setNotesSaved(false), 1500);
  }

  function saveTitle() {
    setEditingTitle(false);
    if (titleDraft !== caseDetail?.title) patchCase({ title: titleDraft });
  }

  function cyclePriority() {
    const next = PRIORITIES[(PRIORITIES.indexOf(caseDetail?.priority) + 1) % PRIORITIES.length];
    patchCase({ priority: next });
  }

  function cycleStatus() {
    const next = STATUSES[(STATUSES.indexOf(caseDetail?.status) + 1) % STATUSES.length];
    patchCase({ status: next });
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
            <button onClick={() => setShowNewForm(true)}
              style={{ ...amberBtn, width: "100%", fontSize: "0.65rem", letterSpacing: "0.08em", padding: "6px 10px" }}>
              ＋ NEW CASE
            </button>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              <input autoFocus value={newTitle} onChange={e => setNewTitle(e.target.value)}
                onKeyDown={e => { if (e.key === "Enter") createCase(); if (e.key === "Escape") { setShowNewForm(false); setNewTitle(""); } }}
                placeholder="Case title…"
                style={{ ...M, fontSize: "0.65rem", background: "var(--bg-elevated)",
                  border: "1px solid var(--border-normal)", borderRadius: "2px",
                  padding: "5px 8px", color: "var(--text-primary)", outline: "none",
                  width: "100%", boxSizing: "border-box" }} />
              <div style={{ display: "flex", gap: "6px" }}>
                <button onClick={createCase} disabled={creating || !newTitle.trim()}
                  style={{ ...amberBtn, flex: 1, fontSize: "0.60rem", letterSpacing: "0.06em", padding: "4px" }}>
                  {creating ? "…" : "CREATE"}
                </button>
                <button onClick={() => { setShowNewForm(false); setNewTitle(""); }}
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
          ) : cases.length === 0 ? (
            <div style={{ ...M, padding: "24px 12px", fontSize: "0.65rem", color: "var(--text-dim)", lineHeight: 1.6 }}>
              No cases yet. Save a trace from the Trace tab to create one.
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
        ) : caseDetail ? (
          <div style={{ opacity: closed ? 0.7 : 1, display: "flex", flexDirection: "column", gap: "18px", maxWidth: "720px" }}>

            {/* Header */}
            <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
              {editingTitle ? (
                <input autoFocus value={titleDraft} onChange={e => setTitleDraft(e.target.value)}
                  onBlur={saveTitle}
                  onKeyDown={e => { if (e.key === "Enter") saveTitle(); if (e.key === "Escape") { setEditingTitle(false); setTitleDraft(caseDetail.title); } }}
                  style={{ ...M, fontSize: "0.85rem", fontWeight: 600, background: "var(--bg-elevated)",
                    border: "1px solid var(--accent-amber)", borderRadius: "2px", padding: "3px 6px",
                    color: "var(--text-primary)", outline: "none", minWidth: "200px" }} />
              ) : (
                <h2 onClick={() => { setEditingTitle(true); setTitleDraft(caseDetail.title); }} title="Click to edit"
                  style={{ ...M, fontSize: "0.85rem", fontWeight: 600, margin: 0, color: "var(--text-primary)",
                    cursor: "pointer", textDecoration: closed ? "line-through" : "none" }}>
                  {caseDetail.title}
                </h2>
              )}
              <Badge priority={caseDetail.priority} onClick={cyclePriority} />
              <span onClick={cycleStatus} title="Click to cycle status"
                style={{ ...M, fontSize: "0.60rem", letterSpacing: "0.06em",
                  color: closed ? "var(--text-dim)" : "var(--text-secondary)",
                  background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
                  borderRadius: "2px", padding: "2px 6px", cursor: "pointer", userSelect: "none" }}>
                {(caseDetail.status ?? "open").replace("_", " ").toUpperCase()}
              </span>
            </div>

            {/* Metadata */}
            <div style={{ display: "flex", flexWrap: "wrap", gap: "20px",
              borderTop: "1px solid var(--border-dim)", paddingTop: "12px" }}>
              {caseDetail.seed_address && (
                <MetaCell label="SEED ADDRESS"><CopyAddress address={caseDetail.seed_address} showFull /></MetaCell>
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
              </div>
              <textarea value={notesDraft} onChange={e => setNotesDraft(e.target.value)}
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
                      <button onClick={() => onReopenTrace(p)}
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
                return (
                  <div key={art.id ?? i} style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-dim)",
                    borderRadius: "2px", padding: "8px 12px", ...M, fontSize: "0.63rem", color: "var(--text-dim)" }}>
                    {art.artifact_type}{art.created_at ? ` — ${new Date(art.created_at).toLocaleString()}` : ""}
                  </div>
                );
              })}
            </div>

          </div>
        ) : null}
      </div>
    </div>
  );
}
