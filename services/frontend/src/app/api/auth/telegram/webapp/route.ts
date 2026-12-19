import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { decodeJwt } from "jose";
import { telegramWebAppAuth, BackendError } from "@/lib/api";
import { SESSION_COOKIE_NAME, SESSION_FALLBACK_COOKIE_NAME, CAMPAIGN_COOKIE_NAME } from "@/lib/session";
import { isSecureRequest } from "@/lib/request";
import { retryAfterHeaders } from "@/lib/response-status";
import { normalizeCampaignLabel } from "@/lib/campaign-attribution";
import { hasTermsConsent } from "@/lib/auth-consent";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  let initData = "";
  let termsAccepted = false;
  try {
    const body: unknown = await request.json();
    if (body && typeof body === "object") {
      if (typeof (body as { init_data?: unknown }).init_data === "string") {
        initData = (body as { init_data: string }).init_data;
      }
      termsAccepted = hasTermsConsent((body as { [key: string]: unknown }).terms_accepted);
    }
  } catch {
    // falls through to the missing-initData response below
  }

  if (!initData) {
    return NextResponse.json({ error: "missing_init_data" }, { status: 400 });
  }
  if (!termsAccepted) {
    return NextResponse.json({ error: "terms_required" }, { status: 400 });
  }

  try {
    const campaignLabel = normalizeCampaignLabel((await cookies()).get(CAMPAIGN_COOKIE_NAME)?.value) ?? undefined;
    const result = await telegramWebAppAuth(initData, { campaignLabel, termsAccepted: true });
    const { exp } = decodeJwt(result.access_token);
    const maxAge = exp ? Math.max(0, exp - Math.floor(Date.now() / 1000)) : undefined;

    const secure = isSecureRequest(request);
    const response = NextResponse.json({ ok: true });
    const cookie = {
      httpOnly: true,
      secure,
      sameSite: secure ? "none" : "lax",
      partitioned: secure,
      path: "/",
      maxAge,
    } as const;
    response.cookies.set(SESSION_COOKIE_NAME, result.access_token, cookie);
    response.cookies.delete(CAMPAIGN_COOKIE_NAME);
    response.cookies.set(SESSION_FALLBACK_COOKIE_NAME, result.access_token, {
      ...cookie,
      partitioned: false,
    });
    return response;
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const headers = err instanceof BackendError ? retryAfterHeaders(err.retryAfterSeconds) : undefined;
    return NextResponse.json({ error: "webapp_auth_failed" }, { status, headers });
  }
}
