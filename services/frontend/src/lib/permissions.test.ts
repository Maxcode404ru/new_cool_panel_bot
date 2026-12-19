import { test } from "node:test";
import assert from "node:assert/strict";
import { hasPermission, SUPERADMIN_PERMISSION, ADMIN_PERMISSION } from "./permissions.ts";

test("hasPermission: superadmin wildcard grants any key", () => {
  assert.equal(hasPermission([SUPERADMIN_PERMISSION], ADMIN_PERMISSION), true);
  assert.equal(hasPermission([SUPERADMIN_PERMISSION], "admin.support"), true);
  assert.equal(hasPermission([SUPERADMIN_PERMISSION], "anything-at-all"), true);
});

test("hasPermission: exact key match grants that key only", () => {
  assert.equal(hasPermission([ADMIN_PERMISSION], ADMIN_PERMISSION), true);
  assert.equal(hasPermission(["admin.support"], "admin.support"), true);
  assert.equal(hasPermission(["admin.support"], "admin.commerce"), false);
});

test("hasPermission: empty list grants nothing", () => {
  assert.equal(hasPermission([], ADMIN_PERMISSION), false);
});

test("hasPermission: unrelated keys don't leak into each other", () => {
  assert.equal(hasPermission(["admin.support", "admin.marketing"], "admin.database"), false);
});
