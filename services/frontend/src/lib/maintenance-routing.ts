export function isAdminPath(pathname: string): boolean {
  return pathname === "/admin" || pathname.startsWith("/admin/");
}

export function shouldRedirectForMaintenance(active: boolean, pathname: string, isAdmin: boolean): boolean {
  if (!active || !pathname || pathname === "/dashboard" || pathname.startsWith("/503")) return false;
  return !(isAdmin && isAdminPath(pathname));
}
