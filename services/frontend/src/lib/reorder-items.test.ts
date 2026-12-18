import assert from "node:assert/strict";
import test from "node:test";
import { moveItem } from "./reorder-items.ts";
test("reordering preserves all entries and moves in both directions", () => {
  const original = ["a", "b", "c"];
  assert.deepEqual(moveItem(original, 2, 0), ["c", "a", "b"]);
  assert.deepEqual(moveItem(original, 0, 2), ["b", "c", "a"]);
  assert.deepEqual(original, ["a", "b", "c"]);
  assert.deepEqual(moveItem(original, -1, 0), original);
});
