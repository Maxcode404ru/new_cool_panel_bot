import { NextResponse } from "next/server";
import { BackendError, fetchTurnstileConfig } from "@/lib/api";
import { retryAfterHeaders } from "@/lib/response-status";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    return NextResponse.json(await fetchTurnstileConfig(), {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    const status = error instanceof BackendError ? error.status : 502;
    const headers = error instanceof BackendError ? retryAfterHeaders(error.retryAfterSeconds) : undefined;
    return NextResponse.json({ error: "turnstile_config_unavailable" }, { status, headers });
  }
}
