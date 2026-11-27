import assert from "node:assert/strict";
import test from "node:test";
import { reconcilePresence, type PresenceEntry } from "./presence.ts";

const none = new Set<string>();

function entry(key: string, present = true): PresenceEntry<string> {
  return { key, element: key, present };
}

test("reconcilePresence renders new children as present", () => {
  assert.deepEqual(reconcilePresence([], [{ key: "a", element: "a" }], "sync", none), [entry("a")]);
});

test("reconcilePresence keeps a removed child as exiting until it has exited", () => {
  assert.deepEqual(reconcilePresence([entry("a")], [], "sync", none), [entry("a", false)]);
  assert.deepEqual(reconcilePresence([entry("a", false)], [], "sync", new Set(["a"])), []);
});

test("reconcilePresence keeps the last element of an exiting child", () => {
  const [exiting] = reconcilePresence([{ key: "a", element: "old", present: true }], [], "sync", none);
  assert.equal(exiting.element, "old");
});

test("reconcilePresence brings an exiting child back when it is rendered again", () => {
  assert.deepEqual(
    reconcilePresence([entry("a", false)], [{ key: "a", element: "a" }], "sync", none),
    [entry("a")]
  );
});

test("reconcilePresence sync mode renders the entering and exiting child together", () => {
  assert.deepEqual(
    reconcilePresence([entry("a")], [{ key: "b", element: "b" }], "sync", none),
    [entry("b"), entry("a", false)]
  );
});

test("reconcilePresence wait mode holds the entering child until the exit completes", () => {
  assert.deepEqual(reconcilePresence([entry("a")], [{ key: "b", element: "b" }], "wait", none), [entry("a", false)]);
  assert.deepEqual(
    reconcilePresence([entry("a", false)], [{ key: "b", element: "b" }], "wait", new Set(["a"])),
    [entry("b")]
  );
});

test("reconcilePresence inserts a new child after its preceding sibling", () => {
  assert.deepEqual(
    reconcilePresence(
      [entry("a"), entry("c")],
      [{ key: "a", element: "a" }, { key: "b", element: "b" }, { key: "c", element: "c" }],
      "sync",
      none
    ),
    [entry("a"), entry("b"), entry("c")]
  );
});
