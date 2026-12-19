import { test } from "node:test";
import assert from "node:assert/strict";
import {
  buildEmployeePayload,
  campaignScopePayload,
  employeeDisplayName,
  employeeErrorKey,
  groupPermissions,
  mapEmployeeProxyError,
  parseEmployeeCreateInput,
  parseEmployeeUpdateInput,
  parsePositiveInteger,
  permissionsPayload,
  presetForRole,
  resolveEmployeeIdentity,
  samePermissionSet,
  sortUniqueIds,
  type AdminEmployee,
  type EmployeeRolesCatalog,
} from "./admin-employees.ts";

const CATALOG: EmployeeRolesCatalog = {
  roles: [
    { key: "admin", permissions: ["admin", "admin.analytics", "admin.commerce"], campaign_scoped: false },
    { key: "analyst", permissions: ["admin", "admin.analytics"], campaign_scoped: false },
    { key: "partner", permissions: ["admin", "admin.marketing.campaigns"], campaign_scoped: true },
  ],
  permissions: ["admin", "admin.analytics", "admin.marketing.campaigns", "admin.commerce"],
};

function employee(overrides: Partial<AdminEmployee> = {}): AdminEmployee {
  return {
    user_id: 7,
    telegram_id: 100200300,
    username: "staffer",
    first_name: null,
    last_name: null,
    role: "analyst",
    permissions: ["admin", "admin.analytics"],
    campaign_ids: null,
    is_owner: false,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

test("employeeDisplayName: full name, then username, then Telegram/user id", () => {
  assert.equal(employeeDisplayName(employee({ first_name: "Иван", last_name: "Петров" })), "Иван Петров");
  assert.equal(employeeDisplayName(employee({ first_name: "Иван" })), "Иван");
  assert.equal(employeeDisplayName(employee()), "@staffer");
  assert.equal(employeeDisplayName(employee({ username: null })), "TG 100200300");
  assert.equal(employeeDisplayName(employee({ username: null, telegram_id: null })), "#7");
  assert.equal(employeeDisplayName(employee({ username: null, telegram_id: null, user_id: null })), "—");
});

test("groupPermissions: groups by catalog family preserving order", () => {
  const groups = groupPermissions(["admin", "admin.analytics", "admin.database", "admin.database.manage", "admin.commerce"]);
  assert.deepEqual(groups, [
    { category: "general", permissions: ["admin"] },
    { category: "analytics", permissions: ["admin.analytics"] },
    { category: "database", permissions: ["admin.database", "admin.database.manage"] },
    { category: "commerce", permissions: ["admin.commerce"] },
  ]);
});

test("presetForRole: reads the catalog and falls back to null", () => {
  assert.equal(presetForRole(CATALOG, "partner")?.campaign_scoped, true);
  assert.deepEqual(presetForRole(CATALOG, "analyst")?.permissions, ["admin", "admin.analytics"]);
  assert.equal(presetForRole(CATALOG, "owner"), null);
  assert.equal(presetForRole(CATALOG, "unknown"), null);
});

test("samePermissionSet: order-independent set equality", () => {
  assert.equal(samePermissionSet(["admin", "admin.analytics"], ["admin.analytics", "admin"]), true);
  assert.equal(samePermissionSet(["admin"], ["admin", "admin.analytics"]), false);
  assert.equal(samePermissionSet(["admin", "admin"], ["admin"]), false);
});

test("permissionsPayload: preset-equal selection is omitted on create and null on update", () => {
  const preset = ["admin", "admin.analytics"];
  assert.equal(permissionsPayload(["admin.analytics", "admin"], preset, "create"), undefined);
  assert.equal(permissionsPayload(["admin.analytics", "admin"], preset, "update"), null);
  assert.deepEqual(permissionsPayload(["admin", "admin.commerce"], preset, "create"), ["admin", "admin.commerce"]);
  assert.deepEqual(permissionsPayload(["admin", "admin.commerce"], preset, "update"), ["admin", "admin.commerce"]);
});

test("permissionsPayload: duplicates are normalized before comparison", () => {
  assert.equal(permissionsPayload(["admin", "admin"], ["admin"], "update"), null);
});

test("sortUniqueIds: drops invalid values, deduplicates and sorts", () => {
  assert.deepEqual(sortUniqueIds([3, 1, 3, 0, -2, 2.5, 2]), [1, 2, 3]);
  assert.deepEqual(sortUniqueIds([]), []);
});

test("campaignScopePayload: non-partner roles omit the field entirely", () => {
  assert.deepEqual(campaignScopePayload(false, "all", [1, 2]), {});
  assert.deepEqual(campaignScopePayload(false, "selected", []), {});
});

test("campaignScopePayload: all is null, selected is the exact list including empty", () => {
  assert.deepEqual(campaignScopePayload(true, "all", [1, 2]), { campaign_ids: null });
  assert.deepEqual(campaignScopePayload(true, "selected", [2, 1, 2]), { campaign_ids: [1, 2] });
  assert.deepEqual(campaignScopePayload(true, "selected", []), { campaign_ids: [] });
});

test("parsePositiveInteger: digits only, positive safe integers", () => {
  assert.equal(parsePositiveInteger("42"), 42);
  assert.equal(parsePositiveInteger(" 42 "), 42);
  assert.equal(parsePositiveInteger("0"), null);
  assert.equal(parsePositiveInteger("-1"), null);
  assert.equal(parsePositiveInteger("1.5"), null);
  assert.equal(parsePositiveInteger("abc"), null);
  assert.equal(parsePositiveInteger(""), null);
  assert.equal(parsePositiveInteger("99999999999999999999"), null);
});

test("resolveEmployeeIdentity: exactly one identifier", () => {
  assert.deepEqual(resolveEmployeeIdentity("5", ""), { identity: { user_id: 5 } });
  assert.deepEqual(resolveEmployeeIdentity("", "100200"), { identity: { telegram_id: 100200 } });
  assert.deepEqual(resolveEmployeeIdentity("", ""), { error: "identity_required" });
  assert.deepEqual(resolveEmployeeIdentity("5", "100200"), { error: "identity_ambiguous" });
  assert.deepEqual(resolveEmployeeIdentity("x", ""), { error: "identity_invalid" });
  assert.deepEqual(resolveEmployeeIdentity("", "0"), { error: "identity_invalid" });
});

test("buildEmployeePayload: create omits preset permissions and non-partner scope", () => {
  const result = buildEmployeePayload({
    mode: "create",
    userId: "5",
    telegramId: "",
    role: "analyst",
    presetPermissions: ["admin", "admin.analytics"],
    selectedPermissions: ["admin", "admin.analytics"],
    campaignScoped: false,
    campaignMode: "all",
    campaignIds: [1],
  });
  assert.deepEqual(result, { payload: { user_id: 5, role: "analyst" } });
});

test("buildEmployeePayload: create keeps a custom override and partner scope", () => {
  const result = buildEmployeePayload({
    mode: "create",
    userId: "",
    telegramId: "100200",
    role: "partner",
    presetPermissions: ["admin", "admin.marketing.campaigns"],
    selectedPermissions: ["admin", "admin.marketing.campaigns", "admin.analytics"],
    campaignScoped: true,
    campaignMode: "selected",
    campaignIds: [3, 2, 3],
  });
  assert.deepEqual(result, {
    payload: {
      telegram_id: 100200,
      role: "partner",
      permissions: ["admin", "admin.marketing.campaigns", "admin.analytics"],
      campaign_ids: [2, 3],
    },
  });
});

test("buildEmployeePayload: create rejects a missing or duplicated identity", () => {
  const base = {
    mode: "create" as const,
    role: "admin",
    presetPermissions: ["admin"],
    selectedPermissions: ["admin"],
    campaignScoped: false,
    campaignMode: "all" as const,
    campaignIds: [],
  };
  assert.deepEqual(buildEmployeePayload({ ...base, userId: "", telegramId: "" }), { error: "identity_required" });
  assert.deepEqual(buildEmployeePayload({ ...base, userId: "1", telegramId: "2" }), { error: "identity_ambiguous" });
  assert.deepEqual(buildEmployeePayload({ ...base, userId: "abc", telegramId: "" }), { error: "identity_invalid" });
});

test("buildEmployeePayload: edit always sends role and resets preset-equal permissions", () => {
  const result = buildEmployeePayload({
    mode: "edit",
    role: "support",
    presetPermissions: ["admin", "admin.support"],
    selectedPermissions: ["admin", "admin.support"],
    campaignScoped: false,
    campaignMode: "selected",
    campaignIds: [4],
  });
  assert.deepEqual(result, { payload: { role: "support", permissions: null } });
});

test("buildEmployeePayload: edit partner sends explicit campaign scope", () => {
  const unrestricted = buildEmployeePayload({
    mode: "edit",
    role: "partner",
    presetPermissions: ["admin"],
    selectedPermissions: ["admin"],
    campaignScoped: true,
    campaignMode: "all",
    campaignIds: [4],
  });
  assert.deepEqual(unrestricted, { payload: { role: "partner", permissions: null, campaign_ids: null } });

  const hiddenAll = buildEmployeePayload({
    mode: "edit",
    role: "partner",
    presetPermissions: ["admin"],
    selectedPermissions: ["admin"],
    campaignScoped: true,
    campaignMode: "selected",
    campaignIds: [],
  });
  assert.deepEqual(hiddenAll, { payload: { role: "partner", permissions: null, campaign_ids: [] } });
});

test("buildEmployeePayload: a role is required", () => {
  const result = buildEmployeePayload({
    mode: "edit",
    role: "",
    presetPermissions: [],
    selectedPermissions: [],
    campaignScoped: false,
    campaignMode: "all",
    campaignIds: [],
  });
  assert.deepEqual(result, { error: "role_required" });
});

test("employeeErrorKey: maps every documented backend code, ignores unknown ones", () => {
  assert.equal(employeeErrorKey("admin_permission_required"), "error_permission_required");
  assert.equal(employeeErrorKey("campaign_access_denied"), "error_campaign_denied");
  assert.equal(employeeErrorKey("owner_access_immutable"), "error_owner_immutable");
  assert.equal(employeeErrorKey("user_banned"), "error_user_banned");
  assert.equal(employeeErrorKey("employee_user_not_found"), "error_user_not_found");
  assert.equal(employeeErrorKey("employee_not_found"), "error_not_found");
  assert.equal(employeeErrorKey("employee_already_exists"), "error_already_exists");
  assert.equal(employeeErrorKey("invalid_admin_permission"), "error_invalid_permission");
  assert.equal(employeeErrorKey("campaign_scope_invalid"), "error_campaign_scope_invalid");
  assert.equal(employeeErrorKey("campaign_scope_not_applicable"), "error_campaign_scope_not_applicable");
  assert.equal(employeeErrorKey("invalid_admin_role"), "error_invalid_role");
  assert.equal(employeeErrorKey("something_else"), null);
  assert.equal(employeeErrorKey(undefined), null);
  assert.equal(employeeErrorKey({ detail: "employee_not_found" }), null);
});

test("mapEmployeeProxyError: keeps status and only known details", () => {
  assert.deepEqual(mapEmployeeProxyError(403, "admin_permission_required"), { status: 403, detail: "admin_permission_required" });
  assert.deepEqual(mapEmployeeProxyError(403, "campaign_access_denied"), { status: 403, detail: "campaign_access_denied" });
  assert.deepEqual(mapEmployeeProxyError(403, "owner_access_immutable"), { status: 403, detail: "owner_access_immutable" });
  assert.deepEqual(mapEmployeeProxyError(404, "employee_not_found"), { status: 404, detail: "employee_not_found" });
  assert.deepEqual(mapEmployeeProxyError(404, "employee_user_not_found"), { status: 404, detail: "employee_user_not_found" });
  assert.deepEqual(mapEmployeeProxyError(409, "employee_already_exists"), { status: 409, detail: "employee_already_exists" });
  assert.deepEqual(mapEmployeeProxyError(422, "invalid_admin_permission"), { status: 422, detail: "invalid_admin_permission" });
  assert.deepEqual(mapEmployeeProxyError(422, "campaign_scope_invalid"), { status: 422, detail: "campaign_scope_invalid" });
  assert.deepEqual(mapEmployeeProxyError(422, "campaign_scope_not_applicable"), { status: 422, detail: "campaign_scope_not_applicable" });
  assert.deepEqual(mapEmployeeProxyError(422, "invalid_admin_role"), { status: 422, detail: "invalid_admin_role" });
});

test("mapEmployeeProxyError: unknown detail is dropped, status preserved", () => {
  assert.deepEqual(mapEmployeeProxyError(422, { loc: ["body"] }), { status: 422 });
  assert.deepEqual(mapEmployeeProxyError(500, "internal trace"), { status: 500 });
  assert.deepEqual(mapEmployeeProxyError(401, "Invalid or expired token"), { status: 401 });
});

test("parseEmployeeCreateInput: accepts typed identifiers and optional fields", () => {
  assert.deepEqual(
    parseEmployeeCreateInput({ user_id: 1, role: "admin", permissions: ["admin"], campaign_ids: null }),
    { input: { user_id: 1, role: "admin", permissions: ["admin"], campaign_ids: null } },
  );
  assert.deepEqual(
    parseEmployeeCreateInput({ telegram_id: 9, role: "partner", campaign_ids: [1, 2] }),
    { input: { telegram_id: 9, role: "partner", campaign_ids: [1, 2] } },
  );
});

test("parseEmployeeCreateInput: rejects malformed bodies", () => {
  assert.deepEqual(parseEmployeeCreateInput(null), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput([]), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin" }), { input: { role: "admin" } });
  assert.deepEqual(parseEmployeeCreateInput({}), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: 5 }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "" }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin", user_id: 0 }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin", user_id: "1" }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin", permissions: "admin" }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin", permissions: [1] }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin", campaign_ids: [0] }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeCreateInput({ role: "admin", extra: true }), { error: "invalid_body" });
});

test("parseEmployeeUpdateInput: accepts subsets including explicit nulls", () => {
  assert.deepEqual(parseEmployeeUpdateInput({ role: "support" }), { input: { role: "support" } });
  assert.deepEqual(parseEmployeeUpdateInput({ permissions: null }), { input: { permissions: null } });
  assert.deepEqual(parseEmployeeUpdateInput({ campaign_ids: [] }), { input: { campaign_ids: [] } });
});

test("parseEmployeeUpdateInput: rejects empty, unknown or malformed bodies", () => {
  assert.deepEqual(parseEmployeeUpdateInput({}), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeUpdateInput(null), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeUpdateInput({ role: null }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeUpdateInput({ role: "admin", user_id: 1 }), { error: "invalid_body" });
  assert.deepEqual(parseEmployeeUpdateInput({ permissions: [""] }), { error: "invalid_body" });
});
