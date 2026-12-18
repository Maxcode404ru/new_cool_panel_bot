import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { decodeJwt } from "jose";
import {
  externalLoginCallback,
  isSessionResponse,
  bindReferral,
  BackendError,
  EXTERNAL_AUTH_PROVIDERS,
  type LinkableProvider,
} from "@/lib/api";
import { SESSION_COOKIE_NAME, REFERRAL_COOKIE_NAME, CAMPAIGN_COOKIE_NAME, verifySession } from "@/lib/session";
import { isValidRefCode, isFinalReferralBindResult } from "@/lib/referral";
import { getPublicOrigin } from "@/lib/request";
import { MERGE_CHALLENGE_COOKIE, MERGE_CHALLENGE_MAX_AGE } from "@/lib/merge-challenge";
import { parseBannedDetail } from "@/lib/auth-guard";
import { oauthCookieName, verifyOAuthBinding } from "@/lib/oauth-browser-binding";

const LINKABLE_PROVIDERS = EXTERNAL_AUTH_PROVIDERS.filter((p) => p !== "telegram") as LinkableProvider[];

function redirectToLogin(
  origin: string,
  error: string,
  extra?: Record<string, string>,
  next?: string,
): NextResponse {
  const url = new URL("/login", origin);
  url.searchParams.set("error", error);
  for (const [key, value] of Object.entries(extra ?? {})) url.searchParams.set(key, value);
  if (next) url.searchParams.set("next", next);
  return NextResponse.redirect(url);
}

function redirectToProfile(origin: string, params: Record<string, string>): NextResponse {
  const url = new URL("/profile", origin);
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
  return NextResponse.redirect(url);
}

async function handleCallback(request: Request, provider: string): Promise<NextResponse> {
  const origin = getPublicOrigin(request);

  if (!LINKABLE_PROVIDERS.includes(provider as LinkableProvider)) {
    return redirectToLogin(origin, "generic");
  }

  const searchParams = new URL(request.url).searchParams;
  const code = searchParams.get("code");
  const state = searchParams.get("state");

  const existingToken = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const hadSession = existingToken ? Boolean(await verifySession(existingToken)) : false;

  const binding = state ? verifyOAuthBinding(
    (await cookies()).get(oauthCookieName(state))?.value, state, provider
  ) : null;
  const nextPath = binding?.mode === "login" ? binding.returnPath : undefined;
  if (!code || !state || !binding || searchParams.getAll("state").length !== 1 || searchParams.getAll("code").length !== 1) {
    return hadSession
      ? redirectToProfile(origin, { integration_error: "generic" })
      : redirectToLogin(origin, "generic", undefined, nextPath);
  }

  try {
    const result = await externalLoginCallback(provider, code, state);

    if (isSessionResponse(result)) {
      const { exp } = decodeJwt(result.access_token);
      const maxAge = exp ? Math.max(0, exp - Math.floor(Date.now() / 1000)) : undefined;

      const response = NextResponse.redirect(new URL(nextPath ?? "/dashboard", origin));
      response.cookies.set(SESSION_COOKIE_NAME, result.access_token, {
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
          const bindResult = await bindReferral(result.access_token, refCode);
          if (isFinalReferralBindResult(bindResult)) {
            response.cookies.delete(REFERRAL_COOKIE_NAME);
          }
        } catch {
          // Transient failure: keep the 24-hour referral cookie for a later retry.
        }
      }

      return response;
    }

    // LinkResult
    if (result.result === "merge_confirmation_required" && result.challenge_token) {
      const response = redirectToProfile(origin, { merge_pending: "1" });
      response.cookies.set(
        MERGE_CHALLENGE_COOKIE,
        JSON.stringify({ token: result.challenge_token, provider }),
        {
          httpOnly: true,
          secure: process.env.NODE_ENV === "production",
          sameSite: "lax",
          path: "/",
          maxAge: MERGE_CHALLENGE_MAX_AGE,
        }
      );
      return response;
    }

    return redirectToProfile(origin, { linked: provider });
  } catch (err) {
    if (err instanceof BackendError) {
      const detail = typeof err.detail === "string" ? err.detail : "";
      if (hadSession) {
        return redirectToProfile(origin, { integration_error: detail || "generic" });
      }
      if (err.status === 403) {
        const banned = parseBannedDetail(detail);
        return redirectToLogin(origin, "banned", {
          ...(banned?.reason ? { reason: banned.reason } : {}),
          ...(banned?.until ? { until: banned.until } : {}),
        }, nextPath);
      }
      if (err.status === 409 && detail === "potential_legacy_identity_support_required") {
        return redirectToLogin(origin, "external_support_required", undefined, nextPath);
      }
      if (err.status === 401) {
        return redirectToLogin(origin, "expired", undefined, nextPath);
      }
      return redirectToLogin(origin, "external_failed", undefined, nextPath);
    }
    return hadSession
      ? redirectToProfile(origin, { integration_error: "generic" })
      : redirectToLogin(origin, "generic", undefined, nextPath);
  }
}

/** Browser-facing external OAuth callback for GET /api/auth/{provider}/callback. */
export async function handleExternalOAuthCallback(request: Request, provider: string): Promise<NextResponse> {
  const state = new URL(request.url).searchParams.get("state");
  const response = await handleCallback(request, provider);
  if (state) response.cookies.set(oauthCookieName(state), "", {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  return response;
}
