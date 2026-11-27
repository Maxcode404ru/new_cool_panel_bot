import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  BackendUnreachableError,
  fetchAdminBrandingSettings,
  fetchAdminS3Settings,
  fetchAdminTelegramSettings,
  fetchAdminMaintenanceSettings,
  fetchAdminNotificationSettings,
  fetchAdminPaymentSettings,
  fetchAdminRateLimitSettings,
  fetchAdminReferralSettings,
  fetchAdminTurnstileSettings,
  fetchAdminUpdateSettings,
  updateAdminMaintenanceSettings,
  updateAdminNotificationSettings,
  updateAdminPaymentSettings,
  updateAdminRateLimitSettings,
  updateAdminReferralSettings,
  updateAdminTurnstileSettings,
  updateAdminBrandingSettings,
  updateAdminS3Settings,
  updateAdminTelegramSettings,
  updateAdminUpdateSettings,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { requireAdminSession } from "@/lib/route-guard";

type SettingsSection =
  | "branding"
  | "notifications"
  | "telegram"
  | "s3"
  | "updates"
  | "maintenance"
  | "rate-limits"
  | "turnstile"
  | "payments"
  | "referral";

function isSettingsSection(value: string): value is SettingsSection {
  return [
    "branding",
    "notifications",
    "telegram",
    "s3",
    "updates",
    "maintenance",
    "rate-limits",
    "turnstile",
    "payments",
    "referral",
  ].includes(value);
}

function errorResponse(error: unknown): NextResponse {
  const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
  const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
  return NextResponse.json({ error: "settings_request_failed", detail }, { status });
}

function fetchSettings(section: SettingsSection, token: string) {
  switch (section) {
    case "branding": return fetchAdminBrandingSettings(token);
    case "notifications": return fetchAdminNotificationSettings(token);
    case "telegram": return fetchAdminTelegramSettings(token);
    case "s3": return fetchAdminS3Settings(token);
    case "updates": return fetchAdminUpdateSettings(token);
    case "maintenance": return fetchAdminMaintenanceSettings(token);
    case "rate-limits": return fetchAdminRateLimitSettings(token);
    case "turnstile": return fetchAdminTurnstileSettings(token);
    case "payments": return fetchAdminPaymentSettings(token);
    case "referral": return fetchAdminReferralSettings(token);
  }
}

function updateSettings(section: SettingsSection, token: string, body: unknown) {
  switch (section) {
    case "branding": return updateAdminBrandingSettings(token, body as Record<string, unknown>);
    case "notifications": return updateAdminNotificationSettings(token, body as Record<string, unknown>);
    case "telegram": return updateAdminTelegramSettings(token, body as Record<string, unknown>);
    case "s3": return updateAdminS3Settings(token, body as Record<string, unknown>);
    case "updates": return updateAdminUpdateSettings(token, body as Record<string, unknown>);
    case "maintenance": return updateAdminMaintenanceSettings(token, body as Record<string, unknown>);
    case "rate-limits": return updateAdminRateLimitSettings(token, body as Record<string, unknown>);
    case "turnstile": return updateAdminTurnstileSettings(token, body as Record<string, unknown>);
    case "payments": return updateAdminPaymentSettings(token, body as Record<string, unknown>);
    case "referral": return updateAdminReferralSettings(token, body as Record<string, unknown>);
  }
}

export async function GET(_request: Request, { params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (!isSettingsSection(section)) return NextResponse.json({ error: "unknown_settings_section" }, { status: 404 });
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    const settings = await fetchSettings(section, token);
    return NextResponse.json(stripWriteOnlyFields(settings));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}

export async function PATCH(request: Request, { params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (!isSettingsSection(section)) return NextResponse.json({ error: "unknown_settings_section" }, { status: 404 });
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const settings = await updateSettings(section, token, body);
    return NextResponse.json(stripWriteOnlyFields(settings));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}
