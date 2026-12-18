import { NextResponse } from "next/server";
import { BackendError, verifyTurnstileChallenge } from "@/lib/api";
import { retryAfterHeaders } from "@/lib/response-status";
import { TURNSTILE_CLEARANCE_COOKIE_NAME } from "@/lib/turnstile";
import { getOptionalSessionToken } from "@/lib/turnstile-server";

export const dynamic = "force-dynamic";

interface VerifyBody {
  token?: unknown;
  challenge?: unknown;
}

export async function POST(request: Request) {
  let body: VerifyBody;
  try {
    body = await request.json() as VerifyBody;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  if (
    typeof body.token !== "string" || body.token.length === 0 || body.token.length > 2048
    || typeof body.challenge !== "string" || body.challenge.length === 0 || body.challenge.length > 4096
  ) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await verifyTurnstileChallenge(await getOptionalSessionToken(), {
      token: body.token,
      challenge: body.challenge,
    });
    const response = NextResponse.json(result, { headers: { "Cache-Control": "no-store" } });
    if (typeof result.clearance === "string" && result.clearance && typeof result.clearance_expires_at === "number") {
      const maxAge = Math.max(1, result.clearance_expires_at - Math.floor(Date.now() / 1000));
      response.cookies.set(TURNSTILE_CLEARANCE_COOKIE_NAME, result.clearance, {
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "lax",
        path: "/",
        maxAge,
      });
    }
    return response;
  } catch (error) {
    const status = error instanceof BackendError ? error.status : 502;
    const headers = error instanceof BackendError ? retryAfterHeaders(error.retryAfterSeconds) : undefined;
    return NextResponse.json({ error: "turnstile_verification_failed" }, { status, headers });
  }
}
