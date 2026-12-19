// Maps admin page paths to the backend permission that guards them. The
// backend remains the authorization boundary; this table only lets the UI
// hide navigation, cards and pages the session cannot use.
//
// Keys mirror `ADMIN_ROUTE_RULES` in the backend `admin_permissions.py`.

export interface AdminSectionRule {
  /** Path prefix below `/admin` without a trailing slash. */
  prefix: string;
  permission: string;
}

// Ordered most-specific first; matching also prefers the longest prefix.
export const ADMIN_SECTION_PERMISSIONS: readonly AdminSectionRule[] = [
  { prefix: "/admin/administration/access-roles", permission: "admin.employees" },
  { prefix: "/admin/administration", permission: "admin.administration" },
  { prefix: "/admin/analytics", permission: "admin.analytics" },
  { prefix: "/admin/commerce", permission: "admin.commerce" },
  { prefix: "/admin/content", permission: "admin.content" },
  { prefix: "/admin/database/bulk-actions", permission: "admin.database.bulk" },
  { prefix: "/admin/database/subscription-abuse", permission: "admin.database.security" },
  { prefix: "/admin/database", permission: "admin.database" },
  { prefix: "/admin/marketing/ad-campaigns", permission: "admin.marketing.campaigns" },
  { prefix: "/admin/marketing", permission: "admin.marketing" },
  { prefix: "/admin/security", permission: "admin.database.security" },
  { prefix: "/admin/support", permission: "admin.support" },
  { prefix: "/admin/tools/backup", permission: "admin.backups" },
  { prefix: "/admin/tools/db-migration", permission: "admin.migrations" },
  { prefix: "/admin/tools/restore", permission: "admin.backups" },
  { prefix: "/admin/tools/s3-storage", permission: "admin.backups" },
  { prefix: "/admin", permission: "admin" },
];

function normalizePathname(pathname: string): string {
  const withoutQuery = pathname.split(/[?#]/, 1)[0] ?? "";
  const trimmed = withoutQuery.replace(/\/+$/, "");
  return trimmed || "/";
}

function matchesPrefix(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/**
 * View permission required for an admin page path. Returns `admin` for the
 * panel base and `null` for paths outside `/admin`.
 */
export function requiredAdminPagePermission(pathname: string): string | null {
  const normalized = normalizePathname(pathname);
  if (!matchesPrefix(normalized, "/admin")) return null;
  let best: AdminSectionRule | null = null;
  for (const rule of ADMIN_SECTION_PERMISSIONS) {
    if (!matchesPrefix(normalized, rule.prefix)) continue;
    if (!best || rule.prefix.length > best.prefix.length) best = rule;
  }
  return best?.permission ?? "admin";
}

/** Nav/card helper: whether the session may open the admin path. */
export function canAccessAdminPath(permissions: readonly string[], pathname: string): boolean {
  const required = requiredAdminPagePermission(pathname);
  if (!required) return true;
  return permissions.includes("*") || permissions.includes(required);
}

/**
 * Backend 403 details that mean "this section/action is not allowed", not
 * "the session is invalid". They must not clear the session or redirect to
 * login.
 */
export const ADMIN_PERMISSION_DENIED_DETAILS = [
  "admin_permission_required",
  "campaign_access_denied",
] as const;

export function isAdminPermissionDeniedDetail(detail: unknown): boolean {
  return typeof detail === "string"
    && (ADMIN_PERMISSION_DENIED_DETAILS as readonly string[]).includes(detail);
}
