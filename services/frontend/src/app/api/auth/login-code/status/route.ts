import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { cookies } from "next/headers";
import { decodeJwt } from "jose";
import { telegramLoginCodeStatus, bindReferral, BackendError } from "@/lib/api";
import { SESSION_COOKIE_NAME, REFERRAL_COOKIE_NAME, CAMPAIGN_COOKIE_NAME } from "@/lib/session";
import { isValidRefCode, isFinalReferralBindResult } from "@/lib/referral";
import { retryAfterHeaders } from "@/lib/response-status";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  let pollToken = "";
  try {
    const body: unknown = await request.json();
    if (body && typeof body === "object" && typeof (body as { poll_token?: unknown }).poll_token === "string") {
      pollToken = (body as { poll_token: string }).poll_token;
    }
  } catch {
    // falls through to the missing-token response below
  }

  if (!pollToken) {
    return NextResponse.json({ error: "missing_poll_token" }, { status: 400 });
  }

  try {
    const result = await telegramLoginCodeStatus(pollToken);
    if (result.status !== "confirmed" || !result.session) {
      return NextResponse.json({ status: result.status });
    }

    const { access_token } = result.session;
    const { exp } = decodeJwt(access_token);
    const maxAge = exp ? Math.max(0, exp - Math.floor(Date.now() / 1000)) : undefined;

    const response = NextResponse.json({ status: "confirmed" });
    response.cookies.set(SESSION_COOKIE_NAME, access_token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge,
    });
    response.cookies.delete(CAMPAIGN_COOKIE_NAME);

    const refCode = (await cookies()).get(REFERRAL_COOKIE_NAME)?.value;
    if (isValidRefCode(refCode)) {
      try {
        const bindResult = await bindReferral(access_token, refCode);
        if (isFinalReferralBindResult(bindResult)) {
          response.cookies.delete(REFERRAL_COOKIE_NAME);
        }
      } catch {
        // Transient failure: keep the 24-hour referral cookie for a later retry.
      }
    }

    return response;
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const headers = err instanceof BackendError ? retryAfterHeaders(err.retryAfterSeconds) : undefined;
    return NextResponse.json({ error: "login_code_status_failed" }, { status, headers });
  }
}
