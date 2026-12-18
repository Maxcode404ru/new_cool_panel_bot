import { backendFetch, readErrorDetail, BackendError } from "./client";
import { parseRetryAfterSeconds } from "@/lib/response-status";
import type { ExternalCallbackResult, SessionResponse } from "./external-auth";

export interface TelegramLoginInitResponse {
  authorization_url: string;
}

export interface TelegramCallbackResponse {
  access_token: string;
  token_type: string;
  telegram_id: number;
  is_admin: boolean;
  username: string | null;
  first_name: string | null;
}

export async function telegramLoginInit(
  trustDevice: boolean,
  opts: {
    mode?: "login" | "link";
    token?: string;
    returnPath?: string;
    campaignLabel?: string;
    termsAccepted?: boolean;
  } = {}
): Promise<TelegramLoginInitResponse> {
  const params = new URLSearchParams({ trust_device: String(trustDevice) });
  if (opts.mode) params.set("mode", opts.mode);
  if (opts.returnPath) params.set("return_path", opts.returnPath);
  if (opts.mode !== "link" && opts.campaignLabel) params.set("campaign_label", opts.campaignLabel);
  if (opts.mode !== "link" && opts.termsAccepted) params.set("terms_accepted", "true");
  const res = await backendFetch(`/auth/telegram/login?${params.toString()}`, {
    method: "GET",
    token: opts.token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to initiate Telegram login");
  }
  return res.json();
}

export async function telegramLoginCallback(
  code: string,
  state: string
): Promise<ExternalCallbackResult> {
  const res = await backendFetch("/auth/telegram/callback", {
    method: "POST",
    body: JSON.stringify({ code, state }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Telegram callback exchange failed", detail);
  }
  return res.json();
}

// POST /auth/telegram/webapp (public) — Telegram Mini App auto-login via initData
export async function telegramWebAppAuth(
  initData: string,
  opts: { campaignLabel?: string; termsAccepted?: boolean } = {}
): Promise<TelegramCallbackResponse> {
  const res = await backendFetch("/auth/telegram/webapp", {
    method: "POST",
    body: JSON.stringify({
      init_data: initData,
      ...(opts.campaignLabel ? { campaign_label: opts.campaignLabel } : {}),
      ...(opts.termsAccepted ? { terms_accepted: true } : {}),
    }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    const retryAfter = parseRetryAfterSeconds(res.headers.get("retry-after"));
    throw new BackendError(res.status, "Telegram webapp auth failed", detail, retryAfter);
  }
  return res.json();
}

export interface TelegramLoginCodeResponse {
  code: string;
  poll_token: string;
  expires_at: string;
}

// POST /auth/telegram/login-code?campaign_label=<label> (public); the backend
// reads the label and consent only from the query string.
export async function createTelegramLoginCode(
  opts: { campaignLabel?: string; termsAccepted?: boolean } = {}
): Promise<TelegramLoginCodeResponse> {
  const params = new URLSearchParams();
  if (opts.campaignLabel) params.set("campaign_label", opts.campaignLabel);
  if (opts.termsAccepted) params.set("terms_accepted", "true");
  const query = params.size > 0 ? `?${params.toString()}` : "";
  const res = await backendFetch(`/auth/telegram/login-code${query}`, { method: "POST" });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    const retryAfter = parseRetryAfterSeconds(res.headers.get("retry-after"));
    throw new BackendError(res.status, "Failed to create Telegram login code", detail, retryAfter);
  }
  return res.json();
}

export interface TelegramLoginCodeStatusResponse {
  status: "pending" | "expired" | "confirmed" | "already_used";
  session: SessionResponse | null;
}

export async function telegramLoginCodeStatus(pollToken: string): Promise<TelegramLoginCodeStatusResponse> {
  const res = await backendFetch("/auth/telegram/login-code/status", {
    method: "POST",
    body: JSON.stringify({ poll_token: pollToken }),
  });
  if (!res.ok) {
    const retryAfter = parseRetryAfterSeconds(res.headers.get("retry-after"));
    throw new BackendError(res.status, "Failed to poll Telegram login code status", undefined, retryAfter);
  }
  return res.json();
}
