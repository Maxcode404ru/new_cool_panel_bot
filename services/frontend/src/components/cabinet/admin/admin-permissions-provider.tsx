"use client";

import { createContext, useContext, type ReactNode } from "react";
import { hasPermission } from "@/lib/permissions";

const AdminPermissionsContext = createContext<readonly string[]>([]);

/** Shares the session's granular admin permissions with admin client controls. */
export function AdminPermissionsProvider({
  permissions,
  children,
}: {
  permissions: readonly string[];
  children: ReactNode;
}) {
  return (
    <AdminPermissionsContext.Provider value={permissions}>{children}</AdminPermissionsContext.Provider>
  );
}

export function useAdminPermissions(): readonly string[] {
  return useContext(AdminPermissionsContext);
}

export function useAdminPermission(key: string): boolean {
  return hasPermission(useAdminPermissions(), key);
}

/** Renders its children only when the session holds `permission`. */
export function Can({
  permission,
  children,
  fallback = null,
}: {
  permission: string;
  children: ReactNode;
  fallback?: ReactNode;
}) {
  return useAdminPermission(permission) ? <>{children}</> : <>{fallback}</>;
}
