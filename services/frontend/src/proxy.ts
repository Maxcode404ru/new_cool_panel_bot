import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { LOCALES, DEFAULT_LOCALE, type Locale } from "@/lib/i18n";
import {
  SESSION_COOKIE_NAME,
  SESSION_FALLBACK_COOKIE_NAME,
  REFERRAL_COOKIE_NAME,
  CAMPAIGN_COOKIE_NAME,
  verifySession,
} from "@/lib/session";
import { isValidRefCode } from "@/lib/referral";
import { normalizeCampaignLabel } from "@/lib/campaign-attribution";
import { hasPermission, ADMIN_PERMISSION } from "@/lib/permissions";
import { requiredAdminPagePermission } from "@/lib/admin-section-permissions";
import { isSecureRequest } from "@/lib/request";
import { sanitizeNextPath } from "@/lib/navigation";
import {
  getRequestForwardingContext,
  INTERNAL_CLIENT_CONTEXT_HEADER,
  INTERNAL_CLIENT_IP_HEADER,
  INTERNAL_FORWARDED_HOST_HEADER,
  INTERNAL_FORWARDED_PROTO_HEADER,
  INTERNAL_UI_CONTEXT_HEADER,
} from "@/lib/request-forwarding";
import {
  TURNSTILE_CLEARANCE_HEADER,
  TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
} from "@/lib/turnstile";
import { isPageFormPost, isServerActionRequest } from "@/lib/server-action-request";
import { isPublicSeoPath } from "@/lib/public-routes";
import { authenticatedLandingRedirect } from "@/lib/landing-redirect";
import { EXTERNAL_AUTH_PUBLIC_PATHS } from "@/lib/public-auth-paths";

const LANG_COOKIE_NAME = "twentur_lang";

const PUBLIC_PATHS = [
  "/login",
  "/subscription/open",
  "/turnstile",
  "/503",
  "/api/auth/telegram/login",
  "/api/auth/telegram/callback",
  ...EXTERNAL_AUTH_PUBLIC_PATHS,
  "/api/auth/logout",
  "/api/auth/telegram/webapp",
  "/api/auth/clear-session",
  // Same-origin backend readiness check used by the public 503 experience.
  "/api/health/ready",
  "/api/maintenance",
  "/api/security/turnstile",
  "/api/auth/login-code",
  "/information",
  "/api/information/visibility",
  "/403",
  "/status",
];
const ADMIN_API_PREFIX = "/api/cabinet/admin";
const ADMIN_PAGE_PREFIX = "/admin";
const NOT_FOUND_PATH = "/404";
const REFERRAL_LINK_PATTERN = /^\/r\/([^/]+)$/;
const CAMPAIGN_LINK_PATTERN = /^\/c\/([^/]+)$/;
const REFERRAL_COOKIE_MAX_AGE = 60 * 60 * 24;
const CAMPAIGN_COOKIE_MAX_AGE = 60 * 60 * 24;

function detectLocale(request: NextRequest): Locale {
  const cookieLocale = request.cookies.get(LANG_COOKIE_NAME)?.value;
  if (cookieLocale && (LOCALES as readonly string[]).includes(cookieLocale)) {
    return cookieLocale as Locale;
  }

  const acceptLanguage = request.headers.get("accept-language") ?? "";
  const preferred = acceptLanguage.split(",")[0]?.split("-")[0]?.toLowerCase() ?? "";
  return (LOCALES as readonly string[]).includes(preferred)
    ? (preferred as Locale)
    : DEFAULT_LOCALE;
}

function isPublicPath(pathname: string, method: string): boolean {
  if (pathname === "/" || isPublicSeoPath(pathname)) return true;

  // Project logos, fonts and branded QR images are public branding assets;
  // keep the unauthenticated access limited to exact read-only routes.
  if (
    (
      pathname === "/api/branding/logo"
      || pathname === "/api/branding/font"
      || pathname === "/api/branding/favicon"
      || pathname === "/api/branding/qr"
      || pathname === "/api/flags"
      || /^\/api\/flags\/[a-z]{2}(?:-[a-z0-9]{1,3})?\.svg$/.test(pathname)
    )
    && method === "GET"
  ) {
    return true;
  }
  return PUBLIC_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

function isAdminApiPath(pathname: string): boolean {
  return pathname === ADMIN_API_PREFIX || pathname.startsWith(`${ADMIN_API_PREFIX}/`);
}

function isAdminPagePath(pathname: string): boolean {
  return pathname === ADMIN_PAGE_PREFIX || pathname.startsWith(`${ADMIN_PAGE_PREFIX}/`);
}

function withLocaleCookie(request: NextRequest, response: NextResponse, locale: Locale): NextResponse {
  if (!request.cookies.get(LANG_COOKIE_NAME)) {
    const secure = isSecureRequest(request);
    response.cookies.set(LANG_COOKIE_NAME, locale, {
      maxAge: 60 * 60 * 24 * 365,
      sameSite: secure ? "none" : "lax",
      secure,
      partitioned: secure,
      path: "/",
    });
  }
  return response;
}

function setReferralCookie(response: NextResponse, code: string): void {
  response.cookies.set(REFERRAL_COOKIE_NAME, code, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: REFERRAL_COOKIE_MAX_AGE,
  });
}

function setCampaignCookie(response: NextResponse, label: string): void {
  response.cookies.set(CAMPAIGN_COOKIE_NAME, label, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: CAMPAIGN_COOKIE_MAX_AGE,
  });
}

function withReferralCookie(request: NextRequest, response: NextResponse): NextResponse {
  if (request.nextUrl.pathname !== "/login") {
    return response;
  }
  const ref = request.nextUrl.searchParams.get("ref");
  if (isValidRefCode(ref)) {
    setReferralCookie(response, ref);
  }
  return response;
}

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  if (isServerActionRequest(request) || isPageFormPost(request, pathname)) {
    return NextResponse.json({ error: "unsupported_server_action" }, { status: 400 });
  }

  const locale = detectLocale(request);

  const primaryToken = request.cookies.get(SESSION_COOKIE_NAME)?.value;
  const fallbackToken = request.cookies.get(SESSION_FALLBACK_COOKIE_NAME)?.value;
  const token = primaryToken ?? fallbackToken;
  const session = token ? await verifySession(token) : null;

  const referralMatch = pathname.match(REFERRAL_LINK_PATTERN);
  if (referralMatch) {
    const destination = session ? "/dashboard" : "/login";
    const response = NextResponse.redirect(new URL(destination, request.url));
    const code = decodeURIComponent(referralMatch[1]);
    if (!session && isValidRefCode(code)) {
      setReferralCookie(response, code);
    }
    return withLocaleCookie(request, response, locale);
  }

  const campaignMatch = pathname.match(CAMPAIGN_LINK_PATTERN);
  if (campaignMatch) {
    let rawLabel: string | null = null;
    try {
      rawLabel = decodeURIComponent(campaignMatch[1]);
    } catch {
      rawLabel = null;
    }
    const campaignLabel = normalizeCampaignLabel(rawLabel);
    const response = NextResponse.redirect(new URL(session ? "/dashboard" : "/login", request.url));
    if (session) response.cookies.delete(CAMPAIGN_COOKIE_NAME);
    else if (campaignLabel) setCampaignCookie(response, campaignLabel);
    return withLocaleCookie(request, response, locale);
  }

  if (!isPublicPath(pathname, request.method) && !session) {
    const loginUrl = new URL("/login", request.url);
    loginUrl.searchParams.set("next", pathname + request.nextUrl.search);
    return withLocaleCookie(request, NextResponse.redirect(loginUrl), locale);
  }

  const landingDestination = authenticatedLandingRedirect(pathname, Boolean(session));
  if (landingDestination) {
    return withLocaleCookie(request, NextResponse.redirect(new URL(landingDestination, request.url)), locale);
  }

  if (pathname === "/login" && session) {
    const destination = sanitizeNextPath(request.nextUrl.searchParams.get("next"));
    return withLocaleCookie(request, NextResponse.redirect(new URL(destination, request.url)), locale);
  }

  if (isAdminPagePath(pathname) && session && !hasPermission(session.permissions, ADMIN_PERMISSION)) {
    const notFoundHeaders = new Headers(request.headers);
    notFoundHeaders.set("x-twentur-locale", locale);
    notFoundHeaders.set("x-twentur-pathname", encodeURIComponent(pathname + request.nextUrl.search));
    return withLocaleCookie(
      request,
      NextResponse.rewrite(new URL(NOT_FOUND_PATH, request.url), {
        request: { headers: notFoundHeaders },
        status: 404,
      }),
      locale,
    );
  }

  if (isAdminPagePath(pathname) && session && hasPermission(session.permissions, ADMIN_PERMISSION)) {
    const required = requiredAdminPagePermission(pathname);
    if (required && !hasPermission(session.permissions, required)) {
      const forbiddenHeaders = new Headers(request.headers);
      forbiddenHeaders.set("x-twentur-locale", locale);
      forbiddenHeaders.set("x-twentur-pathname", encodeURIComponent(pathname + request.nextUrl.search));
      return withLocaleCookie(
        request,
        NextResponse.rewrite(new URL("/403", request.url), {
          request: { headers: forbiddenHeaders },
          status: 403,
        }),
        locale,
      );
    }
  }

  if (isAdminApiPath(pathname) && (!session || !hasPermission(session.permissions, ADMIN_PERMISSION))) {
    return NextResponse.json({ error: "forbidden" }, { status: 403 });
  }

  const forwarding = getRequestForwardingContext(request);
  const requestHeaders = new Headers(request.headers);
  requestHeaders.delete("x-forwarded-for");
  requestHeaders.delete("x-real-ip");
  requestHeaders.delete(INTERNAL_CLIENT_IP_HEADER);
  requestHeaders.delete(INTERNAL_FORWARDED_PROTO_HEADER);
  requestHeaders.delete(INTERNAL_FORWARDED_HOST_HEADER);
  requestHeaders.delete(INTERNAL_UI_CONTEXT_HEADER);
  requestHeaders.delete(INTERNAL_CLIENT_CONTEXT_HEADER);
  requestHeaders.delete(TURNSTILE_CLEARANCE_HEADER);
  if (forwarding.clientIp) requestHeaders.set(INTERNAL_CLIENT_IP_HEADER, forwarding.clientIp);
  if (forwarding.proto) {
    requestHeaders.set("x-forwarded-proto", forwarding.proto);
    requestHeaders.set(INTERNAL_FORWARDED_PROTO_HEADER, forwarding.proto);
  } else {
    requestHeaders.delete("x-forwarded-proto");
  }
  if (forwarding.host) {
    requestHeaders.set("x-forwarded-host", forwarding.host);
    requestHeaders.set(INTERNAL_FORWARDED_HOST_HEADER, forwarding.host);
  } else {
    requestHeaders.delete("x-forwarded-host");
  }
  requestHeaders.set(INTERNAL_UI_CONTEXT_HEADER, "1");
  if (session?.client_context === TURNSTILE_TELEGRAM_MINI_APP_CONTEXT) {
    requestHeaders.set(INTERNAL_CLIENT_CONTEXT_HEADER, TURNSTILE_TELEGRAM_MINI_APP_CONTEXT);
  }
  if (!primaryToken && fallbackToken) {
    const cookieHeader = requestHeaders.get("cookie");
    requestHeaders.set(
      "cookie",
      `${cookieHeader ? `${cookieHeader}; ` : ""}${SESSION_COOKIE_NAME}=${fallbackToken}`,
    );
  }
  requestHeaders.set("x-twentur-locale", locale);
  requestHeaders.set("x-twentur-pathname", encodeURIComponent(pathname + request.nextUrl.search));
  if (session) {
    requestHeaders.set("x-twentur-uid", session.sub);
  }

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  return withReferralCookie(request, withLocaleCookie(request, response, locale));
}

export const config = {
  matcher: ["/((?!_next|favicon\\.ico|.*\\.[a-zA-Z0-9]{1,8}$).*)"],
};
