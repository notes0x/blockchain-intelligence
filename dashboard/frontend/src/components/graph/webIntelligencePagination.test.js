import assert from "node:assert/strict";
import { test } from "node:test";
import {
  getNextWebMentionCount,
  INITIAL_WEB_MENTION_COUNT,
  MAX_WEB_MENTION_COUNT,
} from "./webIntelligencePagination.js";

test("public intelligence reveals the next five mentions", () => {
  assert.equal(getNextWebMentionCount(INITIAL_WEB_MENTION_COUNT, 20), 15);
});

test("the final reveal stops at the twenty-result ceiling", () => {
  assert.equal(getNextWebMentionCount(15, 20), 20);
  assert.equal(getNextWebMentionCount(15, 25), MAX_WEB_MENTION_COUNT);
  assert.equal(getNextWebMentionCount(20, 25), 20);
});

test("the final reveal does not exceed the available mentions", () => {
  assert.equal(getNextWebMentionCount(10, 12), 12);
});
