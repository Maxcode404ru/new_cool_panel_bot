// Pure helpers for the "Сотрудники" staff-access section: payload building,
// preset resolution, identity validation and backend error mapping. No
// Next.js or server-only imports so `node --test` can load it directly.

export type EmployeeRole = "owner" | "admin" | "analyst" | "developer" | "support" | "partner";

export interface AdminEmployee {
  user_id: number | null;
  telegram_id: number | null;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
  role: EmployeeRole | string;
  permissions: string[];
  campaign_ids: number[] | null;
  is_owner: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface EmployeeRolePreset {
  key: string;
  permissions: string[];
  campaign_scoped: boolean;
}

/** GET /api/admin/employees/roles; authoritative role and permission catalog. */
export interface EmployeeRolesCatalog {
  roles: EmployeeRolePreset[];
  permissions: string[];
}

export interface AdminEmployeeCreateInput {
  user_id?: number;
  telegram_id?: number;
  role: string;
  permissions?: string[] | null;
  campaign_ids?: number[] | null;
}

export interface AdminEmployeeUpdateInput {
  role?: string;
  permissions?: string[] | null;
  campaign_ids?: number[] | null;
}

export type CampaignScopeMode = "all" | "selected";

// ── Display helpers ──────────────────────────────────────────────────────

export function employeeDisplayName(employee: AdminEmployee): string {
  const full = [employee.first_name, employee.last_name]
    .filter((part): part is string => Boolean(part && part.trim()))
    .join(" ")
    .trim();
  if (full) return full;
  if (employee.username) return `@${employee.username}`;
  if (employee.telegram_id !== null) return `TG ${employee.telegram_id}`;
  if (employee.user_id !== null) return `#${employee.user_id}`;
  return "—";
}

/**
 * Groups permission keys by their catalog family (`admin.analytics` →
 * `analytics`) while preserving the catalog order inside each group.
 */
export function groupPermissions(keys: readonly string[]): { category: string; permissions: string[] }[] {
  const groups: { category: string; permissions: string[] }[] = [];
  for (const key of keys) {
    const category = key === "admin" ? "general" : (key.split(".")[1] ?? "general");
    const existing = groups.find((group) => group.category === category);
    if (existing) existing.permissions.push(key);
    else groups.push({ category, permissions: [key] });
  }
  return groups;
}

// ── Presets and permission payloads ──────────────────────────────────────

export function presetForRole(catalog: EmployeeRolesCatalog, role: string): EmployeeRolePreset | null {
  return catalog.roles.find((preset) => preset.key === role) ?? null;
}

export function uniqueStrings(values: readonly string[]): string[] {
  return [...new Set(values)];
}

export function samePermissionSet(left: readonly string[], right: readonly string[]): boolean {
  if (left.length !== right.length) return false;
  const rightSet = new Set(right);
  return left.every((value) => rightSet.has(value));
}

/**
 * `permissions` field for a create/update request:
 * - equal to the role preset → omitted on create (server fills it) and
 *   `null` on update (reset to the current preset);
 * - custom selection → explicit array.
 */
export function permissionsPayload(
  selected: readonly string[],
  preset: readonly string[],
  mode: "create" | "update",
): string[] | null | undefined {
  const normalized = uniqueStrings(selected);
  if (samePermissionSet(normalized, preset)) {
    return mode === "create" ? undefined : null;
  }
  return normalized;
}

// ── Campaign scope ───────────────────────────────────────────────────────

export function sortUniqueIds(ids: readonly number[]): number[] {
  return [...new Set(ids.filter((id) => Number.isSafeInteger(id) && id > 0))].sort((a, b) => a - b);
}

/**
 * `campaign_ids` field: only campaign-scoped roles (partner) accept a value.
 * `all` is unrestricted (`null`); `selected` sends the exact list, and an
 * empty list intentionally hides every campaign.
 */
export function campaignScopePayload(
  campaignScoped: boolean,
  mode: CampaignScopeMode,
  ids: readonly number[],
): { campaign_ids?: number[] | null } {
  if (!campaignScoped) return {};
  return { campaign_ids: mode === "all" ? null : sortUniqueIds(ids) };
}

// ── Identity and payload building ────────────────────────────────────────

export type EmployeeIdentity = { user_id: number } | { telegram_id: number };

export function parsePositiveInteger(value: string): number | null {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null;
}

export function resolveEmployeeIdentity(
  userId: string,
  telegramId: string,
): { identity: EmployeeIdentity } | { error: "identity_required" | "identity_ambiguous" | "identity_invalid" } {
  const hasUser = userId.trim().length > 0;
  const hasTelegram = telegramId.trim().length > 0;
  if (!hasUser && !hasTelegram) return { error: "identity_required" };
  if (hasUser && hasTelegram) return { error: "identity_ambiguous" };
  if (hasUser) {
    const parsed = parsePositiveInteger(userId);
    return parsed === null ? { error: "identity_invalid" } : { identity: { user_id: parsed } };
  }
  const parsed = parsePositiveInteger(telegramId);
  return parsed === null ? { error: "identity_invalid" } : { identity: { telegram_id: parsed } };
}

export interface EmployeePayloadInput {
  mode: "create" | "edit";
  /** Create-mode form values. */
  userId?: string;
  telegramId?: string;
  role: string;
  presetPermissions: readonly string[];
  selectedPermissions: readonly string[];
  campaignScoped: boolean;
  campaignMode: CampaignScopeMode;
  campaignIds: readonly number[];
}

export type EmployeePayloadResult =
  | { payload: AdminEmployeeCreateInput | AdminEmployeeUpdateInput }
  | { error: string };

export function buildEmployeePayload(input: EmployeePayloadInput): EmployeePayloadResult {
  if (!input.role) return { error: "role_required" };
  const permissions = permissionsPayload(
    input.selectedPermissions,
    input.presetPermissions,
    input.mode === "create" ? "create" : "update",
  );
  const campaign = campaignScopePayload(input.campaignScoped, input.campaignMode, input.campaignIds);

  if (input.mode === "create") {
    const identity = resolveEmployeeIdentity(input.userId ?? "", input.telegramId ?? "");
    if ("error" in identity) return { error: identity.error };
    const payload: AdminEmployeeCreateInput = { ...identity.identity, role: input.role };
    if (permissions !== undefined) payload.permissions = permissions;
    if ("campaign_ids" in campaign) payload.campaign_ids = campaign.campaign_ids;
    return { payload };
  }

  const payload: AdminEmployeeUpdateInput = {
    role: input.role,
    permissions: permissions ?? null,
  };
  if ("campaign_ids" in campaign) payload.campaign_ids = campaign.campaign_ids;
  return { payload };
}

// ── Backend error mapping ────────────────────────────────────────────────

/** Backend detail → locale key under `admin_staff.error_by_code`. */
export const EMPLOYEE_ERROR_KEYS = {
  admin_permission_required: "error_permission_required",
  campaign_access_denied: "error_campaign_denied",
  owner_access_immutable: "error_owner_immutable",
  user_banned: "error_user_banned",
  employee_user_not_found: "error_user_not_found",
  employee_not_found: "error_not_found",
  employee_already_exists: "error_already_exists",
  invalid_admin_permission: "error_invalid_permission",
  campaign_scope_invalid: "error_campaign_scope_invalid",
  campaign_scope_not_applicable: "error_campaign_scope_not_applicable",
  invalid_admin_role: "error_invalid_role",
} as const;

export function employeeErrorKey(detail: unknown): string | null {
  if (typeof detail !== "string" || !Object.hasOwn(EMPLOYEE_ERROR_KEYS, detail)) return null;
  return EMPLOYEE_ERROR_KEYS[detail as keyof typeof EMPLOYEE_ERROR_KEYS];
}

const KNOWN_PROXY_DETAILS: Record<number, readonly string[]> = {
  403: ["admin_permission_required", "campaign_access_denied", "owner_access_immutable", "user_banned"],
  404: ["employee_user_not_found", "employee_not_found"],
  409: ["employee_already_exists"],
  422: [
    "invalid_admin_permission",
    "campaign_scope_invalid",
    "campaign_scope_not_applicable",
    "invalid_admin_role",
  ],
};

/**
 * Keeps the backend status and only forwards a detail the UI knows how to
 * render; unknown details stay in the backend log instead of the browser.
 */
export function mapEmployeeProxyError(status: number, detail: unknown): { status: number; detail?: string } {
  const code = typeof detail === "string" ? detail : null;
  if (code && (KNOWN_PROXY_DETAILS[status] ?? []).includes(code)) {
    return { status, detail: code };
  }
  return { status };
}

// ── Request body validation (BFF) ────────────────────────────────────────

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isPositiveIntegerValue(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value)
    && value.length <= 200
    && value.every((item) => typeof item === "string" && item.length > 0 && item.length <= 200);
}

function isIdArray(value: unknown): value is number[] {
  return Array.isArray(value) && value.length <= 5000 && value.every(isPositiveIntegerValue);
}

const CREATE_FIELDS = new Set(["user_id", "telegram_id", "role", "permissions", "campaign_ids"]);
const UPDATE_FIELDS = new Set(["role", "permissions", "campaign_ids"]);

function hasOnlyFields(body: Record<string, unknown>, allowed: Set<string>): boolean {
  return Object.keys(body).every((key) => allowed.has(key));
}

export function parseEmployeeCreateInput(value: unknown): { input: AdminEmployeeCreateInput } | { error: "invalid_body" } {
  if (!isPlainObject(value) || !hasOnlyFields(value, CREATE_FIELDS)) return { error: "invalid_body" };
  if (typeof value.role !== "string" || value.role.length === 0 || value.role.length > 64) {
    return { error: "invalid_body" };
  }
  const input: AdminEmployeeCreateInput = { role: value.role };
  if (Object.hasOwn(value, "user_id")) {
    if (!isPositiveIntegerValue(value.user_id)) return { error: "invalid_body" };
    input.user_id = value.user_id;
  }
  if (Object.hasOwn(value, "telegram_id")) {
    if (!isPositiveIntegerValue(value.telegram_id)) return { error: "invalid_body" };
    input.telegram_id = value.telegram_id;
  }
  if (Object.hasOwn(value, "permissions")) {
    if (value.permissions !== null && !isStringArray(value.permissions)) return { error: "invalid_body" };
    input.permissions = value.permissions;
  }
  if (Object.hasOwn(value, "campaign_ids")) {
    if (value.campaign_ids !== null && !isIdArray(value.campaign_ids)) return { error: "invalid_body" };
    input.campaign_ids = value.campaign_ids;
  }
  return { input };
}

export function parseEmployeeUpdateInput(value: unknown): { input: AdminEmployeeUpdateInput } | { error: "invalid_body" } {
  if (!isPlainObject(value) || !hasOnlyFields(value, UPDATE_FIELDS)) return { error: "invalid_body" };
  if (Object.keys(value).length === 0) return { error: "invalid_body" };
  const input: AdminEmployeeUpdateInput = {};
  if (Object.hasOwn(value, "role")) {
    if (typeof value.role !== "string" || value.role.length === 0 || value.role.length > 64) {
      return { error: "invalid_body" };
    }
    input.role = value.role;
  }
  if (Object.hasOwn(value, "permissions")) {
    if (value.permissions !== null && !isStringArray(value.permissions)) return { error: "invalid_body" };
    input.permissions = value.permissions;
  }
  if (Object.hasOwn(value, "campaign_ids")) {
    if (value.campaign_ids !== null && !isIdArray(value.campaign_ids)) return { error: "invalid_body" };
    input.campaign_ids = value.campaign_ids;
  }
  return { input };
}
