import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, SESSION_FALLBACK_COOKIE_NAME } from "@/lib/session";
import { getPublicOrigin } from "@/lib/request";

export const dynamic = "force-dynamic";

const ALLOWED_ERRORS = new Set(["banned", "expired"]);

export async function GET(request: NextRequest) {
  const error = request.nextUrl.searchParams.get("error");
  const loginUrl = new URL("/login", getPublicOrigin(request));
  if (error && ALLOWED_ERRORS.has(error)) {
    loginUrl.searchParams.set("error", error);
    if (error === "banned") {
      const reason = request.nextUrl.searchParams.get("reason");
      const until = request.nextUrl.searchParams.get("until");
      if (reason) loginUrl.searchParams.set("reason", reason);
      if (until) loginUrl.searchParams.set("until", until);
    }
  }

  const response = NextResponse.redirect(loginUrl);
  response.cookies.delete(SESSION_COOKIE_NAME);
  response.cookies.delete(SESSION_FALLBACK_COOKIE_NAME);
  return response;
}
