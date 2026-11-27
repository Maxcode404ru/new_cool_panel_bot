import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";
import { BACKEND_UPLOAD_TIMEOUT_MS } from "./backend-request";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import type { TurnstileMode, TurnstileScope, TurnstileStatus } from "@/lib/turnstile";
import type { AdminNotificationEvents } from "@/lib/notification-events";
import {
  parseBrandingAdminSnapshot,
  type BrandingAdminSnapshot,
  type BrandingBackground,
  type BrandingFont,
  type BrandingTheme,
} from "@/lib/branding-appearance";

export type { AdminNotificationEventKey, AdminNotificationEvents } from "@/lib/notification-events";

export interface AdminNotificationTicketSettings {
  main_chat: string | null;
  category_chats: Record<string, string | null>;
  followup_delay_minutes: number;
  sla_enabled: boolean;
  sla_hours: number;
}

export interface AdminNotificationSenderBot {
  mode: "technical";
  username: string | null;
}

export interface AdminNotificationSettings {
  notification_chat: string | null;
  error_chat: string | null;
  timezone: string;
  events: AdminNotificationEvents;
  ticket: AdminNotificationTicketSettings;
  updated_at: string | null;
  sender_bot: AdminNotificationSenderBot;
}

export type AdminBrandingSettings = BrandingAdminSnapshot;

export interface AdminBrandingSettingsUpdate {
  name?: string;
  logo_source_url?: string | null;
  theme?: BrandingTheme;
  background?: BrandingBackground;
  accent_color?: string;
  accent_mid_color?: string;
  accent_bright_color?: string;
  font?: BrandingFont;
}

export function normalizeAdminBrandingSettings(data: Record<string, unknown>): AdminBrandingSettings {
  return parseBrandingAdminSnapshot(data);
}

export interface AdminUpdateRepository {
  service: "frontend" | "backend" | "bot";
  repository: string;
  branch: string;
  enabled: boolean;
  check_interval_hours: number;
  last_checked_at: string | null;
  last_release_tag: string | null;
  last_release_url: string | null;
  latest_release_tag: string | null;
  latest_release_url: string | null;
  update_available: boolean;
  update_command: string | null;
}

export interface AdminUpdateSettings {
  current_versions: {
    frontend: string;
    backend: string | null;
    bot: string | null;
  };
  repositories: AdminUpdateRepository[];
  updated_at: string | null;
  github_api_token_configured: boolean;
}

export interface AdminUpdateSettingsUpdate {
  repositories?: AdminUpdateRepository[];
  github_api_token?: string;
}

export interface AdminTelegramSettings {
  main_bot_configured: boolean;
  main_bot_username: string | null;
  technical_bot_configured: boolean;
  technical_bot_username: string | null;
  custom_bot_api_enabled: boolean;
  custom_bot_api_url: string | null;
  custom_bot_api_credentials_configured: boolean;
  status: string;
}

export interface AdminTelegramSettingsUpdate {
  technical_bot_token?: string;
}

export interface AdminS3Settings {
  enabled: boolean;
  url: string | null;
  bucket: string | null;
  bucket_dir: string;
  region: string;
  access_configured: boolean;
  secret_configured: boolean;
  backup_password_configured: boolean;
  status: string;
  updated_at: string | null;
}

export interface AdminS3SettingsUpdate {
  enabled?: boolean;
  url?: string | null;
  bucket?: string | null;
  bucket_dir?: string | null;
  region?: string | null;
  access_key?: string;
  secret_key?: string;
  backup_password?: string;
}

export type AdminMaintenanceMode = "off" | "manual" | "automatic";

export interface AdminMaintenanceSettings {
  mode: AdminMaintenanceMode;
  enabled: boolean;
  message_ru: string;
  message_en: string;
  ends_at: string | null;
  updated_at: string | null;
}

export interface AdminTurnstileSettings {
  mode: TurnstileMode;
  scope: TurnstileScope;
  cooldown_minutes: number;
  site_key: string | null;
  telegram_mini_app_enabled: boolean;
  secret_key_configured: boolean;
  status: TurnstileStatus;
  updated_at: string | null;
}

export interface AdminTurnstileSettingsUpdate {
  mode?: TurnstileMode;
  scope?: TurnstileScope;
  cooldown_minutes?: number;
  site_key?: string | null;
  telegram_mini_app_enabled?: boolean;
  secret_key?: string;
}

export interface AdminPaymentSettings {
  webhook_base_url: string;
  check_interval_minutes: number;
  check_max_hours: number;
  check_cooldown_seconds: number;
  recreate_cooldown_seconds: number;
  balance_topup_max_amount: number;
  updated_at: string | null;
}

export type AdminPaymentSettingsUpdate = Partial<
  Omit<AdminPaymentSettings, "updated_at">
>;

export interface AdminReferralSettings {
  cashback_percent: number;
  bonus_min_topup: number;
  referrer_bonus: number;
  referred_bonus: number;
  updated_at: string | null;
}

export type AdminReferralSettingsUpdate = Partial<
  Omit<AdminReferralSettings, "updated_at">
>;

export interface PublicMaintenanceStatus {
  active: boolean;
  mode: AdminMaintenanceMode;
  message: string | null;
  ends_at: string | null;
  updated_at: string | null;
}

export const ADMIN_RATE_LIMIT_RULE_KEYS = [
  "public",
  "auth",
  "telegram_login",
  "cabinet_read",
  "cabinet_write",
  "payments",
  "promotions",
  "referrals",
  "support",
  "admin",
  "sse",
] as const;

export type AdminRateLimitRuleKey = (typeof ADMIN_RATE_LIMIT_RULE_KEYS)[number];
export type AdminRateLimitClientType = "frontend" | "bot" | "both";
export type AdminRateLimitIdentity = "ip" | "user" | "user_and_ip";

export interface AdminRateLimitWindow {
  window_seconds: number;
  requests: number;
  burst: number;
}

export interface AdminRateLimitRule extends AdminRateLimitWindow {
  key: AdminRateLimitRuleKey;
  enabled: boolean;
  identity: AdminRateLimitIdentity;
  client_types: AdminRateLimitClientType;
}

export interface AdminRateLimitSettings {
  enabled: boolean;
  global: AdminRateLimitWindow;
  rules: AdminRateLimitRule[];
  updated_at: string | null;
}

export interface AdminInformationVisibility {
  news: boolean;
  faq: boolean;
  documents: boolean;
  updated_at: string | null;
}

async function fetchAdminSettings<T>(token: string, section: string): Promise<T> {
  const res = await backendFetch(`/admin/settings/${section}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, `Failed to fetch admin ${section} settings`, await readErrorDetailUnknown(res));
  }
  return stripWriteOnlyFields(await res.json()) as T;
}

async function updateAdminSettings<T>(token: string, section: string, input: unknown): Promise<T> {
  const res = await backendFetch(`/admin/settings/${section}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, `Failed to update admin ${section} settings`, await readErrorDetailUnknown(res));
  }
  return stripWriteOnlyFields(await res.json()) as T;
}

export function fetchAdminNotificationSettings(token: string): Promise<AdminNotificationSettings> {
  return fetchAdminSettings<AdminNotificationSettings>(token, "notifications");
}

export function updateAdminNotificationSettings(
  token: string,
  input: Partial<AdminNotificationSettings>
): Promise<AdminNotificationSettings> {
  return updateAdminSettings<AdminNotificationSettings>(token, "notifications", input);
}

export function fetchAdminUpdateSettings(token: string): Promise<AdminUpdateSettings> {
  return fetchAdminSettings<AdminUpdateSettings>(token, "updates");
}

export function updateAdminUpdateSettings(
  token: string,
  input: AdminUpdateSettingsUpdate
): Promise<AdminUpdateSettings> {
  return updateAdminSettings<AdminUpdateSettings>(token, "updates", input);
}

export function fetchAdminTelegramSettings(token: string): Promise<AdminTelegramSettings> {
  return fetchAdminSettings<AdminTelegramSettings>(token, "telegram");
}

export function updateAdminTelegramSettings(
  token: string,
  input: AdminTelegramSettingsUpdate
): Promise<AdminTelegramSettings> {
  return updateAdminSettings<AdminTelegramSettings>(token, "telegram", input);
}

export function fetchAdminS3Settings(token: string): Promise<AdminS3Settings> {
  return fetchAdminSettings<AdminS3Settings>(token, "s3");
}

export function updateAdminS3Settings(
  token: string,
  input: AdminS3SettingsUpdate
): Promise<AdminS3Settings> {
  return updateAdminSettings<AdminS3Settings>(token, "s3", input);
}

export function fetchAdminMaintenanceSettings(token: string): Promise<AdminMaintenanceSettings> {
  return fetchAdminSettings<AdminMaintenanceSettings>(token, "maintenance");
}

export function updateAdminMaintenanceSettings(
  token: string,
  input: Partial<AdminMaintenanceSettings>
): Promise<AdminMaintenanceSettings> {
  return updateAdminSettings<AdminMaintenanceSettings>(token, "maintenance", input);
}

export function fetchAdminTurnstileSettings(token: string): Promise<AdminTurnstileSettings> {
  return fetchAdminSettings<AdminTurnstileSettings>(token, "turnstile");
}

export function updateAdminTurnstileSettings(
  token: string,
  input: AdminTurnstileSettingsUpdate,
): Promise<AdminTurnstileSettings> {
  return updateAdminSettings<AdminTurnstileSettings>(token, "turnstile", input);
}

export function fetchAdminPaymentSettings(token: string): Promise<AdminPaymentSettings> {
  return fetchAdminSettings<AdminPaymentSettings>(token, "payments");
}

export function updateAdminPaymentSettings(
  token: string,
  input: AdminPaymentSettingsUpdate,
): Promise<AdminPaymentSettings> {
  return updateAdminSettings<AdminPaymentSettings>(token, "payments", input);
}

export function fetchAdminReferralSettings(token: string): Promise<AdminReferralSettings> {
  return fetchAdminSettings<AdminReferralSettings>(token, "referral");
}

export function updateAdminReferralSettings(
  token: string,
  input: AdminReferralSettingsUpdate,
): Promise<AdminReferralSettings> {
  return updateAdminSettings<AdminReferralSettings>(token, "referral", input);
}

export function fetchAdminRateLimitSettings(token: string): Promise<AdminRateLimitSettings> {
  return fetchAdminSettings<AdminRateLimitSettings>(token, "rate-limits");
}

export function updateAdminRateLimitSettings(
  token: string,
  input: Partial<AdminRateLimitSettings>
): Promise<AdminRateLimitSettings> {
  return updateAdminSettings<AdminRateLimitSettings>(token, "rate-limits", input);
}

export async function fetchAdminBrandingSettings(token: string): Promise<AdminBrandingSettings> {
  return normalizeAdminBrandingSettings(
    await fetchAdminSettings<Record<string, unknown>>(token, "branding"),
  );
}

export async function updateAdminBrandingSettings(
  token: string,
  input: AdminBrandingSettingsUpdate,
): Promise<AdminBrandingSettings> {
  return normalizeAdminBrandingSettings(
    await updateAdminSettings<Record<string, unknown>>(token, "branding", input),
  );
}

export async function uploadAdminBrandingLogo(
  token: string,
  file: File,
  name: string,
): Promise<AdminBrandingSettings> {
  const form = new FormData();
  form.append("file", file);
  form.append("name", name);
  const res = await backendFetch("/admin/settings/branding/logo", {
    method: "POST",
    token,
    body: form,
    timeoutMs: BACKEND_UPLOAD_TIMEOUT_MS,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to upload brand logo", await readErrorDetailUnknown(res));
  }
  return normalizeAdminBrandingSettings(await res.json());
}

export async function uploadAdminBrandingFont(
  token: string,
  file: File,
): Promise<AdminBrandingSettings> {
  const form = new FormData();
  form.append("file", file);
  const res = await backendFetch("/admin/settings/branding/font", {
    method: "POST",
    token,
    body: form,
    timeoutMs: BACKEND_UPLOAD_TIMEOUT_MS,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to upload brand font", await readErrorDetailUnknown(res));
  }
  return normalizeAdminBrandingSettings(await res.json());
}

export async function fetchAdminInformationVisibility(token: string): Promise<AdminInformationVisibility> {
  const res = await backendFetch("/admin/information/visibility", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch information visibility", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function updateAdminInformationVisibility(
  token: string,
  input: Partial<AdminInformationVisibility>
): Promise<AdminInformationVisibility> {
  const res = await backendFetch("/admin/information/visibility", {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update information visibility", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function fetchPublicMaintenance(lang: string): Promise<PublicMaintenanceStatus> {
  const res = await backendFetch(`/maintenance?lang=${encodeURIComponent(lang)}`, { method: "GET" });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch maintenance status", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function fetchPublicInformationVisibility(): Promise<Pick<AdminInformationVisibility, "news" | "faq" | "documents">> {
  const res = await backendFetch("/information/visibility", { method: "GET" });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch information visibility", await readErrorDetailUnknown(res));
  }
  return res.json();
}
