import test from "node:test";
import assert from "node:assert/strict";
import { isPlanIconRejection, planIconInput } from "./plan-icon-input.ts";

test("planIconInput omits unchanged sources so editing a plan survives a source outage", () => {
  assert.deepEqual(planIconInput("https://cdn.example/icon.png", "https://cdn.example/icon.png"), {});
  assert.deepEqual(planIconInput(null, null), {});
});

test("planIconInput sends new sources on creation and replacement", () => {
  const source = "https://cdn.example/new.png";
  assert.deepEqual(planIconInput(source), { icon_source_url: source });
  assert.deepEqual(planIconInput(source, "https://cdn.example/old.png"), { icon_source_url: source });
});

test("planIconInput preserves explicit clearing of a stored icon", () => {
  assert.deepEqual(planIconInput(null, "https://cdn.example/icon.png"), { icon_source_url: null });
  assert.deepEqual(planIconInput(null), { icon_source_url: null });
});

test("isPlanIconRejection recognises only backend icon download failures", () => {
  assert.equal(isPlanIconRejection(422, "Icon source is unavailable"), true);
  assert.equal(isPlanIconRejection(422, "Invalid icon URL"), true);
  assert.equal(isPlanIconRejection(422, "invalid_plan_location_icon"), true);
  assert.equal(isPlanIconRejection(422, "plan_type must be one of ('trial',)"), false);
  assert.equal(isPlanIconRejection(422, "invalid_plan_location_id"), false);
  assert.equal(isPlanIconRejection(422, [{ loc: ["body", "icon_source_url"], msg: "too long" }]), false);
  assert.equal(isPlanIconRejection(502, "Icon source is unavailable"), false);
});
