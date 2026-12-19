import assert from "node:assert/strict";
import test from "node:test";
import { isTemporaryCabinetDependencyError } from "./cabinet-section-errors.ts";

test("recognizes dependency gateway and timeout failures", () => {
  assert.equal(isTemporaryCabinetDependencyError({ status: 502 }), true);
  assert.equal(isTemporaryCabinetDependencyError({ status: 503, detail: "Remnawave unavailable" }), true);
  assert.equal(isTemporaryCabinetDependencyError({ status: 504 }), true);
  assert.equal(isTemporaryCabinetDependencyError({ name: "BackendUnreachableError" }), true);
});

test("does not hide authorization or maintenance responses as dependency failures", () => {
  assert.equal(isTemporaryCabinetDependencyError({ status: 401 }), false);
  assert.equal(isTemporaryCabinetDependencyError({ status: 403 }), false);
  assert.equal(isTemporaryCabinetDependencyError({ status: 503, detail: "maintenance_active" }), false);
  assert.equal(isTemporaryCabinetDependencyError({ status: 500 }), false);
});
