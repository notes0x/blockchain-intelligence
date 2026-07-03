/**
 * resolveDefaultCase.js
 * Pure "which case should this selector default to?" logic, shared by
 * graph/AnnotationEditor.jsx's case picker and TraceTab.jsx's "Save to
 * Case" panel. No D3/DOM/React deps, unit-testable exactly like
 * pathHighlight.js / nodeIntelNormalize.js / intelCompare.js.
 *
 * Priority: the active case (set via ActiveCaseContext, header-level "the
 * case you're currently working in") wins when set; otherwise fall back to
 * a caller-supplied "last picked" value (e.g. AnnotationEditor's own
 * per-browser annotation_last_case_id, predating the active-case concept).
 * Neither present -> "" (no default; the selector shows its placeholder).
 *
 * Always returns a string (or "") — <select> values are strings in the DOM
 * regardless of whether case ids are numbers server-side, so every caller
 * can compare/assign this return value directly without its own coercion.
 */
export function resolveDefaultCase(activeCaseId, lastPickedCaseId) {
  if (activeCaseId != null && String(activeCaseId).trim() !== "") {
    return String(activeCaseId);
  }
  if (lastPickedCaseId != null && String(lastPickedCaseId).trim() !== "") {
    return String(lastPickedCaseId);
  }
  return "";
}
