import "server-only";
import { cookies, headers } from "next/headers";
import { redirect, forbidden, notFound } from "next/navigation";
import { BackendError, BackendUnreachableError } from "@/lib/api";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { hasPermission, ADMIN_PERMISSION } from "@/lib/permissions";
import { isAdminPermissionDeniedDetail } from "@/lib/admin-section-permissions";
import { isAdminPath, shouldRedirectForMaintenance } from "@/lib/maintenance-routing";
import { getTurnstileChallenge } from "@/lib/turnstile";
import { isTemporaryCabinetDependencyError } from "@/lib/cabinet-section-errors";

export function parseBannedDetail(detail: string | undefined): { reason: string | null; until: string | null } | null {
  if (!detail || detail !== "banned" && !detail.startsWith("banned:")) return null;
  if (!detail.startsWith("banned:")) return { reason: null, until: null };
  const params = new URLSearchParams(detail.slice("banned:".length));
  return { reason: params.get("reason") || null, until: params.get("until") || null };
}

function clearSessionRedirectPath(status: 401 | 403, detail?: unknown): string {
  if (status !== 403) return "/api/auth/clear-session?error=expired";
  const banned = typeof detail === "string" ? parseBannedDetail(detail) : null;
  const params = new URLSearchParams({ error: "banned" });
  if (banned?.reason) params.set("reason", banned.reason);
  if (banned?.until) params.set("until", banned.until);
  return `/api/auth/clear-session?${params.toString()}`;
}

async function requestPathname(): Promise<string> {
  const rawPathname = (await headers()).get("x-twentur-pathname");
  if (!rawPathname) return "";
  try {
    return decodeURIComponent(rawPathname).split("?", 1)[0] ?? "";
  } catch {
    return "";
  }
}

async function redirectToServiceUnavailable(): Promise<void> {
  const rawPathname = (await headers()).get("x-twentur-pathname");
  const pathname = rawPathname ? decodeURIComponent(rawPathname) : "/dashboard";
  if (pathname === "/503" || pathname.startsWith("/503?") || pathname.startsWith("/503/")) return;
  redirect(`/503?from=${encodeURIComponent(pathname)}`);
}

function isMaintenanceError(err: unknown): boolean {
  return err instanceof BackendError && err.status === 503 && err.detail === "maintenance_active";
}

function isTurnstileError(err: unknown): boolean {
  return err instanceof BackendError && err.status === 403 && getTurnstileChallenge(err.detail) !== null;
}

async function isAdminRequest(): Promise<boolean> {
  const pathname = await requestPathname();
  if (!isAdminPath(pathname)) return false;
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;
  return session ? hasPermission(session.permissions, ADMIN_PERMISSION) : false;
}

async function redirectToMaintenanceHome(): Promise<void> {
  const pathname = await requestPathname();
  if (!pathname || pathname === "/dashboard" || pathname.startsWith("/503")) return;
  redirect("/dashboard");
}

async function redirectToTurnstile(): Promise<void> {
  const pathname = await requestPathname();
  if (!pathname || pathname === "/turnstile" || pathname.startsWith("/turnstile?")) return;
  redirect(`/turnstile?return=${encodeURIComponent(pathname)}`);
}

export async function redirectIfMaintenanceActive(active: boolean, isAdmin: boolean): Promise<void> {
  const pathname = await requestPathname();
  if (!shouldRedirectForMaintenance(active, pathname, isAdmin)) return;
  redirect("/dashboard");
}

export async function handleAuthorizationError(err: unknown): Promise<null> {
  if (isTurnstileError(err)) {
    await redirectToTurnstile();
  }
  // A missing granular permission is a section/action state, not a broken
  // session: keep the session and let the page render its forbidden state.
  if (err instanceof BackendError && err.status === 403 && isAdminPermissionDeniedDetail(err.detail)) {
    return null;
  }
  if (err instanceof BackendError && (err.status === 403 || err.status === 401)) {
    redirect(clearSessionRedirectPath(err.status, err.detail));
  }
  if (err instanceof BackendUnreachableError) {
    await redirectToServiceUnavailable();
  }
  if (isMaintenanceError(err)) {
    if (await isAdminRequest()) return null;
    await redirectToMaintenanceHome();
  }
  return null;
}

export async function handleOptionalCabinetSectionError(err: unknown): Promise<null> {
  if (isTemporaryCabinetDependencyError(err)) return null;
  return handleAuthorizationError(err);
}

export async function redirectIfAuthorizationError(results: PromiseSettledResult<unknown>[]): Promise<void> {
  for (const result of results) {
    if (result.status !== "rejected") continue;
    if (result.reason instanceof BackendError) {
      const { status, detail } = result.reason;
      if (isTurnstileError(result.reason)) {
        await redirectToTurnstile();
      } else if (isMaintenanceError(result.reason)) {
        if (await isAdminRequest()) continue;
        await redirectToMaintenanceHome();
      } else if (isAdminPermissionDeniedDetail(detail)) {
        continue;
      } else if (status === 403 || status === 401) {
        redirect(clearSessionRedirectPath(status, detail));
      }
    } else if (result.reason instanceof BackendUnreachableError) {
      await redirectToServiceUnavailable();
    }
  }
}

export async function requirePagePermission(
  key: string,
  denial: "not-found" | "forbidden",
): Promise<void> {
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;
  if (session && hasPermission(session.permissions, key)) return;
  if (denial === "not-found") notFound();
  forbidden();
}
