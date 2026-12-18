import assert from "node:assert/strict";
import test from "node:test";
import { isAdminPath, shouldRedirectForMaintenance } from "./maintenance-routing.ts";

test("isAdminPath recognizes the admin root and nested routes only", () => {
  assert.equal(isAdminPath("/admin"), true);
  assert.equal(isAdminPath("/admin/settings"), true);
  assert.equal(isAdminPath("/administrator"), false);
  assert.equal(isAdminPath("/support"), false);
});

test("shouldRedirectForMaintenance keeps the dashboard and service page available", () => {
  assert.equal(shouldRedirectForMaintenance(false, "/support", false), false);
  assert.equal(shouldRedirectForMaintenance(true, "/dashboard", false), false);
  assert.equal(shouldRedirectForMaintenance(true, "/503", false), false);
  assert.equal(shouldRedirectForMaintenance(true, "/503/details", false), false);
});

test("shouldRedirectForMaintenance sends regular cabinet routes home", () => {
  assert.equal(shouldRedirectForMaintenance(true, "/support", false), true);
  assert.equal(shouldRedirectForMaintenance(true, "/tariff", true), true);
});

test("shouldRedirectForMaintenance preserves admin routes for administrators", () => {
  assert.equal(shouldRedirectForMaintenance(true, "/admin", true), false);
  assert.equal(shouldRedirectForMaintenance(true, "/admin/administration/general-settings", true), false);
  assert.equal(shouldRedirectForMaintenance(true, "/admin", false), true);
});
