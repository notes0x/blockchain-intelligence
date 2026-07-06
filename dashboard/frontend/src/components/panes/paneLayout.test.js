import { test } from "node:test";
import assert from "node:assert/strict";
import { resolvePaneLayout, applyManualToggle } from "./paneLayout.js";

const DEFAULTS = {
  setup:   { form: true,  console: false },
  running: { form: false, console: true },
  results: { form: false, console: false },
};

test("resolvePaneLayout returns phase defaults when no prefs", () => {
  assert.deepEqual(resolvePaneLayout(DEFAULTS, null, "setup"),   { form: true,  console: false });
  assert.deepEqual(resolvePaneLayout(DEFAULTS, {},   "running"), { form: false, console: true });
});

test("resolvePaneLayout: manual override wins over the default for its phase only", () => {
  const prefs = applyManualToggle({}, "results", "console", true);
  assert.deepEqual(resolvePaneLayout(DEFAULTS, prefs, "results"), { form: false, console: true });
  // other phases untouched
  assert.deepEqual(resolvePaneLayout(DEFAULTS, prefs, "running"), { form: false, console: true });
  assert.deepEqual(resolvePaneLayout(DEFAULTS, prefs, "setup"),   { form: true,  console: false });
});

test("resolvePaneLayout ignores prefs for panes not in the phase defaults", () => {
  const prefs = { setup: { ghost: true } };
  assert.deepEqual(resolvePaneLayout(DEFAULTS, prefs, "setup"), { form: true, console: false });
});

test("resolvePaneLayout handles unknown phase as empty layout", () => {
  assert.deepEqual(resolvePaneLayout(DEFAULTS, {}, "nope"), {});
});

test("applyManualToggle does not mutate its input and layers per phase", () => {
  const p0 = {};
  const p1 = applyManualToggle(p0, "results", "console", true);
  const p2 = applyManualToggle(p1, "results", "form", true);
  const p3 = applyManualToggle(p2, "running", "console", false);
  assert.deepEqual(p0, {});
  assert.deepEqual(p2.results, { console: true, form: true });
  assert.deepEqual(p3.running, { console: false });
  assert.deepEqual(p3.results, { console: true, form: true });
});

test("applyManualToggle coerces open to boolean", () => {
  const p = applyManualToggle(null, "setup", "form", 0);
  assert.equal(p.setup.form, false);
});
