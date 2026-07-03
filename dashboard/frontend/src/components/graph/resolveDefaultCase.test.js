import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { resolveDefaultCase } from "./resolveDefaultCase.js";

describe("resolveDefaultCase", () => {
  test("active case wins when set, even if a last-picked value also exists", () => {
    assert.equal(resolveDefaultCase(5, 9), "5");
    assert.equal(resolveDefaultCase("5", "9"), "5");
  });

  test("falls back to last-picked when no active case", () => {
    assert.equal(resolveDefaultCase(null, 9), "9");
    assert.equal(resolveDefaultCase(undefined, "9"), "9");
    assert.equal(resolveDefaultCase("", 9), "9");
  });

  test("returns empty string when neither is set", () => {
    assert.equal(resolveDefaultCase(null, null), "");
    assert.equal(resolveDefaultCase(undefined, undefined), "");
    assert.equal(resolveDefaultCase("", ""), "");
  });

  test("always returns a string, even for numeric case ids", () => {
    assert.equal(typeof resolveDefaultCase(5, null), "string");
    assert.equal(typeof resolveDefaultCase(null, 5), "string");
  });

  test("whitespace-only values are treated as unset", () => {
    assert.equal(resolveDefaultCase("   ", 9), "9");
    assert.equal(resolveDefaultCase(null, "   "), "");
  });

  test("case id 0 is a valid id, not treated as unset (falsy-but-real value)", () => {
    assert.equal(resolveDefaultCase(0, 9), "0");
  });
});
