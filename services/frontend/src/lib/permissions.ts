
// Grants every permission, including keys that don't exist yet.
export const SUPERADMIN_PERMISSION = "*";

export const ADMIN_PERMISSION = "admin";

export function hasPermission(permissions: readonly string[], key: string): boolean {
  return permissions.includes(SUPERADMIN_PERMISSION) || permissions.includes(key);
}
