import { createContext, useContext, useState, useEffect, useCallback } from "react";
import { fetchServerState, pushServerStateNow } from "./components/graph/stateSync.js";

/**
 * ActiveCaseContext — "the case you're currently working in," shown in the
 * header and used as the default target for saves and annotations so the
 * analyst stops re-picking a case on every action.
 *
 * NEW: ActiveCase — persistence reuses the Phase-5 /api/state store
 * (no new backend route: /api/state/active_case already exists and is
 * tested) with the same durable, server-wins pattern stateSync.js
 * established elsewhere (InvestigateTab's history, TraceGraph's collapsed
 * clusters): hydrate from localStorage synchronously for first paint, then
 * reconcile against the server on mount so the active case survives a
 * cache clear or a different machine. Every explicit set/clear pushes to
 * the server immediately (pushServerStateNow — a deliberate, low-frequency
 * user action, not a rapid-fire stream that needs debouncing) and writes
 * through to localStorage at the same time, so there's no separate
 * "watch state, push on change" effect to guard against re-pushing a
 * just-received server value.
 *
 * Stored value shape: { id, title } | null — the title is cached alongside
 * the id so the header can show a name without an extra /api/cases round
 * trip on every reload.
 *
 * Cases need the DB (L2_AVAILABLE); when it's down or empty, callers simply
 * never get an id to set here, so this degrades to "no active case" for
 * free — this context has no DB dependency of its own.
 */

const STATE_KEY = "active_case";
const LOCAL_KEY = "active_case";

const ActiveCaseContext = createContext({
  activeCaseId: null,
  activeCaseName: null,
  setActiveCase: () => {},
  clearActiveCase: () => {},
});

function loadLocal() {
  try {
    const raw = localStorage.getItem(LOCAL_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed && parsed.id != null ? parsed : null;
  } catch {
    return null;
  }
}

function saveLocal(value) {
  try {
    if (value) localStorage.setItem(LOCAL_KEY, JSON.stringify(value));
    else localStorage.removeItem(LOCAL_KEY);
  } catch { /* best effort — server copy is the durable source of truth */ }
}

export function ActiveCaseProvider({ children }) {
  const [active, setActive] = useState(() => loadLocal()); // { id, title } | null

  // Reconcile against the server copy once on mount — server wins when
  // present (mirrors fetchServerState's existing "undefined = unset/
  // unreachable, keep using local" contract).
  useEffect(() => {
    let cancelled = false;
    fetchServerState(STATE_KEY).then((serverValue) => {
      if (cancelled || serverValue === undefined) return;
      const next = serverValue && serverValue.id != null ? serverValue : null;
      setActive(next);
      saveLocal(next);
    });
    return () => { cancelled = true; };
  }, []);

  const setActiveCase = useCallback((id, title = null) => {
    const next = id == null ? null : { id, title };
    setActive(next);
    saveLocal(next);
    pushServerStateNow(STATE_KEY, next);
  }, []);

  const clearActiveCase = useCallback(() => setActiveCase(null), [setActiveCase]);

  return (
    <ActiveCaseContext.Provider
      value={{
        activeCaseId: active?.id ?? null,
        activeCaseName: active?.title ?? null,
        setActiveCase,
        clearActiveCase,
      }}
    >
      {children}
    </ActiveCaseContext.Provider>
  );
}

export function useActiveCase() {
  return useContext(ActiveCaseContext);
}
