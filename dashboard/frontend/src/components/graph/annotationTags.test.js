import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { parseTags } from "./annotationTags.js";

describe("parseTags", () => {
  test("splits on commas, trims, lowercases", () => {
    assert.deepEqual(parseTags("Mixer, High-Risk , BRIDGE"), ["mixer", "high-risk", "bridge"]);
  });

  test("splits on newlines too", () => {
    assert.deepEqual(parseTags("mixer\nbridge\ncex"), ["mixer", "bridge", "cex"]);
  });

  test("dedupes case-insensitively, preserving first-seen order", () => {
    assert.deepEqual(parseTags("Mixer, mixer, MIXER, bridge"), ["mixer", "bridge"]);
  });

  test("drops empty entries from stray/consecutive separators", () => {
    assert.deepEqual(parseTags("mixer,,  ,bridge,"), ["mixer", "bridge"]);
  });

  test("empty/null/undefined input yields an empty array", () => {
    assert.deepEqual(parseTags(""), []);
    assert.deepEqual(parseTags(null), []);
    assert.deepEqual(parseTags(undefined), []);
    assert.deepEqual(parseTags("   "), []);
  });

  test("single tag with no separator", () => {
    assert.deepEqual(parseTags("mixer"), ["mixer"]);
  });
});
