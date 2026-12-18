import assert from "node:assert/strict";
import test from "node:test";
import { filterPublicCatalogPlans, isGiftablePlan, isPublicCatalogPlan } from "./plan-visibility.ts";

test("keeps plans without visibility metadata for older backends", () => {
  assert.equal(isPublicCatalogPlan({}), true);
  assert.equal(isPublicCatalogPlan({ is_public: null, privilege_ids: null }), true);
});

test("keeps explicitly public plans and plans with an empty privilege list", () => {
  assert.equal(isPublicCatalogPlan({ is_public: true, privilege_ids: [] }), true);
  assert.equal(isPublicCatalogPlan({ is_public: true }), true);
});

test("removes private, archived, privilege-scoped and contradictory plans", () => {
  assert.equal(isPublicCatalogPlan({ is_public: false, privilege_ids: [] }), false);
  assert.equal(isPublicCatalogPlan({ is_public: true, privilege_ids: [7] }), false);
  assert.equal(isPublicCatalogPlan({ privilege_ids: [7] }), false);
  assert.equal(isPublicCatalogPlan({ is_public: true, is_archived: true, privilege_ids: [] }), false);
  assert.deepEqual(
    filterPublicCatalogPlans([
      { id: 1, is_public: true, privilege_ids: [], name: "PUBLIC", price: "100" },
      { id: 2, is_public: false, name: "PRIVATE", price: "200" },
      { id: 3, privilege_ids: [4], name: "PRIVILEGE", price: "300" },
    ]).map((plan) => plan.name),
    ["PUBLIC"],
  );
});

test("limits gift checkout to public catalog plans", () => {
  assert.equal(isGiftablePlan({}), true);
  assert.equal(isGiftablePlan({ is_public: null }), true);
  assert.equal(isGiftablePlan({ is_public: true }), true);
  assert.equal(isGiftablePlan({ is_public: false }), false);
  assert.equal(isGiftablePlan({ is_public: true, privilege_ids: [7] }), false);
  assert.equal(isGiftablePlan({ privilege_ids: [7] }), false);
});
