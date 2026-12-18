import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ADMIN_SECTION_PERMISSIONS,
  canAccessAdminPath,
  isAdminPermissionDeniedDetail,
  requiredAdminPagePermission,
} from "./admin-section-permissions.ts";

test("requiredAdminPagePermission: admin home only needs the base permission", () => {
  assert.equal(requiredAdminPagePermission("/admin"), "admin");
  assert.equal(requiredAdminPagePermission("/admin/"), "admin");
});

test("requiredAdminPagePermission: sections use their view key", () => {
  assert.equal(requiredAdminPagePermission("/admin/analytics/statistics"), "admin.analytics");
  assert.equal(requiredAdminPagePermission("/admin/database/users/42"), "admin.database");
  assert.equal(requiredAdminPagePermission("/admin/database/bulk-actions"), "admin.database.bulk");
  assert.equal(requiredAdminPagePermission("/admin/database/subscription-abuse"), "admin.database.security");
  assert.equal(requiredAdminPagePermission("/admin/security"), "admin.database.security");
  assert.equal(requiredAdminPagePermission("/admin/commerce/plans/1/edit"), "admin.commerce");
  assert.equal(requiredAdminPagePermission("/admin/marketing/ad-campaigns"), "admin.marketing.campaigns");
  assert.equal(requiredAdminPagePermission("/admin/marketing/promo-codes"), "admin.marketing");
  assert.equal(requiredAdminPagePermission("/admin/support/statistics"), "admin.support");
  assert.equal(requiredAdminPagePermission("/admin/tools/backup"), "admin.backups");
  assert.equal(requiredAdminPagePermission("/admin/tools/db-migration"), "admin.migrations");
  assert.equal(requiredAdminPagePermission("/admin/administration/general-settings"), "admin.administration");
});

test("requiredAdminPagePermission: the most specific prefix wins", () => {
  assert.equal(requiredAdminPagePermission("/admin/administration/access-roles"), "admin.employees");
  assert.equal(requiredAdminPagePermission("/admin/administration/access-roles/extra"), "admin.employees");
  assert.equal(requiredAdminPagePermission("/admin/administration/remnawave"), "admin.administration");
});

test("requiredAdminPagePermission: query strings, fragments and trailing slashes are ignored", () => {
  assert.equal(requiredAdminPagePermission("/admin/support?status=open"), "admin.support");
  assert.equal(requiredAdminPagePermission("/admin/support/#thread"), "admin.support");
  assert.equal(requiredAdminPagePermission("/admin/support/"), "admin.support");
});

test("requiredAdminPagePath: a path that only shares a name prefix is not matched", () => {
  assert.equal(requiredAdminPagePermission("/administrator"), null);
  assert.equal(requiredAdminPagePermission("/admin-tools"), null);
  assert.equal(requiredAdminPagePermission("/dashboard"), null);
});

test("requiredAdminPagePermission: every rule is normalized without a trailing slash", () => {
  for (const rule of ADMIN_SECTION_PERMISSIONS) {
    assert.equal(rule.prefix.endsWith("/"), false, rule.prefix);
    assert.ok(rule.permission.length > 0, rule.prefix);
  }
});

test("canAccessAdminPath: wildcard grants everything", () => {
  assert.equal(canAccessAdminPath(["*"], "/admin/administration/access-roles"), true);
  assert.equal(canAccessAdminPath(["*"], "/admin/support"), true);
});

test("canAccessAdminPath: exact key grants only its section", () => {
  const permissions = ["admin", "admin.support"];
  assert.equal(canAccessAdminPath(permissions, "/admin"), true);
  assert.equal(canAccessAdminPath(permissions, "/admin/support"), true);
  assert.equal(canAccessAdminPath(permissions, "/admin/support/statistics"), true);
  assert.equal(canAccessAdminPath(permissions, "/admin/analytics/statistics"), false);
  assert.equal(canAccessAdminPath(permissions, "/admin/administration/access-roles"), false);
});

test("canAccessAdminPath: a manage key alone does not grant the view section", () => {
  assert.equal(canAccessAdminPath(["admin.employees.manage"], "/admin/administration/access-roles"), false);
});

test("isAdminPermissionDeniedDetail: only the two section/action denials", () => {
  assert.equal(isAdminPermissionDeniedDetail("admin_permission_required"), true);
  assert.equal(isAdminPermissionDeniedDetail("campaign_access_denied"), true);
  assert.equal(isAdminPermissionDeniedDetail("banned:reason=spam"), false);
  assert.equal(isAdminPermissionDeniedDetail("Admin access required"), false);
  assert.equal(isAdminPermissionDeniedDetail("owner_access_immutable"), false);
  assert.equal(isAdminPermissionDeniedDetail(undefined), false);
  assert.equal(isAdminPermissionDeniedDetail({ detail: "admin_permission_required" }), false);
});
