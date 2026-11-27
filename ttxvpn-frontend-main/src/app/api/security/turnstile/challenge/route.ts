import { NextResponse } from "next/server";
import { BackendError, createTurnstileChallenge } from "@/lib/api";
import { retryAfterHeaders } from "@/lib/response-status";
import { getOptionalSessionToken } from "@/lib/turnstile-server";

export const dynamic = "force-dynamic";

export async function POST() {
  try {
    return NextResponse.json(await createTurnstileChallenge(await getOptionalSessionToken()), {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const status = error instanceof BackendError ? error.status : 502;
    const headers = error instanceof BackendError ? retryAfterHeaders(error.retryAfterSeconds) : undefined;
    return NextResponse.json({ error: "turnstile_challenge_failed" }, { status, headers });
  }
}
