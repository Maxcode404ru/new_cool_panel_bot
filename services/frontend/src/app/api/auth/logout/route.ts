import { NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, SESSION_FALLBACK_COOKIE_NAME } from "@/lib/session";
import { getPublicOrigin } from "@/lib/request";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const response = NextResponse.redirect(new URL("/login", getPublicOrigin(request)));
  response.cookies.delete(SESSION_COOKIE_NAME);
  response.cookies.delete(SESSION_FALLBACK_COOKIE_NAME);
  return response;
}
