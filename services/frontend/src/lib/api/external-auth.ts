import { backendFetch, readErrorDetail, BackendError } from "./client";
import {
  EXTERNAL_AUTH_PROVIDERS,
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES,
  type ExternalAuthProvider,
  type LinkableProvider,
} from "@/lib/provider-constants";

export { EXTERNAL_AUTH_PROVIDERS, type ExternalAuthProvider, type LinkableProvider };

export interface ProviderStatus {
  provider: string;
  enabled: boolean;
  available: boolean;
}

// GET /auth/providers (public)
export async function fetchAuthProviders(): Promise<ProviderStatus[]> {
  const res = await backendFetch("/auth/providers", { method: "GET" });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch auth providers");
  }
  return res.json();
}

export interface ExternalLoginInitResponse {
  authorization_url: string;
}

// GET /auth/{provider}/login — mode=login is public, mode=link requires CabinetAuth
export async function externalLoginInit(
  provider: string,
  mode: "login" | "link",
  opts: { token?: string; trustDevice?: boolean; returnPath?: string; campaignLabel?: string; termsAccepted?: boolean } = {}
): Promise<ExternalLoginInitResponse> {
  const params = new URLSearchParams({ mode });
  if (opts.trustDevice) params.set("trust_device", "true");
  if (opts.returnPath) params.set("return_path", opts.returnPath);
  if (mode === "login" && opts.campaignLabel) params.set("campaign_label", opts.campaignLabel);
  if (mode === "login" && opts.termsAccepted) params.set("terms_accepted", "true");
  const res = await backendFetch(`/auth/${provider}/login?${params.toString()}`, {
    method: "GET",
    token: opts.token,
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to initiate external login", detail);
  }
  return res.json();
}

export interface SessionResponse {
  access_token: string;
  token_type: string;
  user_id: number;
  telegram_id: number | null;
  is_admin: boolean;
  username: string | null;
  first_name: string | null;
}

export interface LinkResult {
  result: "linked" | "already_connected" | "merge_confirmation_required";
  challenge_token: string | null;
}

export type ExternalCallbackResult = SessionResponse | LinkResult;

export function isSessionResponse(value: ExternalCallbackResult): value is SessionResponse {
  return "access_token" in value;
}

export async function externalLoginCallback(
  provider: string,
  code: string,
  state: string
): Promise<ExternalCallbackResult> {
  const res = await backendFetch(`/auth/${provider}/callback`, {
    method: "POST",
    body: JSON.stringify({ code, state }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "External auth callback failed", detail);
  }
  return res.json();
}

export interface IntegrationStatus {
  provider: string;
  connected: boolean;
  email: string | null;
  display_name: string | null;
}

// GET /me/integrations (CabinetAuth)
export async function fetchIntegrations(token: string): Promise<IntegrationStatus[]> {
  const res = await backendFetch("/me/integrations", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch integrations");
  }
  return res.json();
}

export interface MergeConfirmResponse {
  result: "merged";
  canonical_user_id: number;
}

// POST /me/integrations/merge/confirm (CabinetAuth)
export async function confirmIntegrationMerge(
  token: string,
  challengeToken: string
): Promise<MergeConfirmResponse> {
  const res = await backendFetch("/me/integrations/merge/confirm", {
    method: "POST",
    token,
    body: JSON.stringify({ challenge_token: challengeToken }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to confirm account merge", detail);
  }
  return res.json();
}

export const SUPPORT_REQUIRED_CODES = [
  "subscription_conflict_support_required",
  "provider_identity_conflict_support_required",
  "telegram_identity_conflict_support_required",
  "referral_conflict_support_required",
  "account_merge_support_required",
  "potential_legacy_identity_support_required",
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES.telegram,
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES.google,
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES.yandex,
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES.discord,
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES.github,
] as const;
export type SupportRequiredCode = (typeof SUPPORT_REQUIRED_CODES)[number];

export function isSupportRequiredCode(detail: unknown): detail is SupportRequiredCode {
  return typeof detail === "string" && (SUPPORT_REQUIRED_CODES as readonly string[]).includes(detail);
}
