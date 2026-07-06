// NEW: PhasePanes — pure pane-layout logic for the phase-aware workspace.
// Each work tab derives a phase (setup | running | results) and declares a
// default open/closed map per phase; a manual toggle is persisted per-tab
// per-phase and wins over the default from then on ("the automation never
// fights the analyst's hand twice"). Kept free of React/DOM so it can be
// unit-tested with `node --test`.

export function resolvePaneLayout(defaults, prefs, phase) {
  const base = defaults[phase] || {};
  const overrides = (prefs && prefs[phase]) || {};
  const out = {};
  for (const paneId of Object.keys(base)) {
    out[paneId] = paneId in overrides ? !!overrides[paneId] : !!base[paneId];
  }
  return out;
}

export function applyManualToggle(prefs, phase, paneId, open) {
  const next = { ...(prefs || {}) };
  next[phase] = { ...(next[phase] || {}), [paneId]: !!open };
  return next;
}

const storageKey = (tabId) => `pane_prefs_${tabId}`;

export function loadPanePrefs(tabId) {
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey(tabId)) || "null");
    return raw && typeof raw === "object" ? raw : {};
  } catch {
    return {};
  }
}

export function savePanePrefs(tabId, prefs) {
  try {
    localStorage.setItem(storageKey(tabId), JSON.stringify(prefs));
  } catch {
    /* best effort — layout falls back to defaults next session */
  }
}
