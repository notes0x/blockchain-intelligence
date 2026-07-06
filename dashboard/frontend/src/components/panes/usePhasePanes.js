import { useState, useRef, useCallback } from "react";
import { resolvePaneLayout, applyManualToggle, loadPanePrefs, savePanePrefs } from "./paneLayout.js";

// NEW: PhasePanes — React binding for paneLayout.js. A phase transition
// re-applies that phase's layout (defaults merged with the analyst's
// persisted manual overrides); a manual toggle updates both the live layout
// and the persisted per-phase preference.
export default function usePhasePanes(tabId, phase, defaults) {
  const prefsRef = useRef(null);
  if (prefsRef.current === null) prefsRef.current = loadPanePrefs(tabId);

  const [panes, setPanes] = useState(() => resolvePaneLayout(defaults, prefsRef.current, phase));
  const prevPhaseRef = useRef(phase);
  const panesRef = useRef(panes);
  panesRef.current = panes;

  // Render-phase derived-state update (the documented React pattern for
  // "adjust state when a prop changes") so the new layout paints in the same
  // frame as the phase change — no flash of the old layout.
  if (phase !== prevPhaseRef.current) {
    prevPhaseRef.current = phase;
    const next = resolvePaneLayout(defaults, prefsRef.current, phase);
    panesRef.current = next;
    setPanes(next);
  }

  const toggle = useCallback((paneId) => {
    const open = !panesRef.current[paneId];
    prefsRef.current = applyManualToggle(prefsRef.current, prevPhaseRef.current, paneId, open);
    savePanePrefs(tabId, prefsRef.current);
    const next = { ...panesRef.current, [paneId]: open };
    panesRef.current = next;
    setPanes(next);
  }, [tabId]);

  return { panes, toggle };
}
