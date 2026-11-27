import { NextResponse } from "next/server";
import { BackendError } from "@/lib/api";

export function campaignProxyError(err: unknown, fallback: string): NextResponse {
  if (!(err instanceof BackendError)) {
    return NextResponse.json({ error: fallback }, { status: 502 });
  }

  const detail = typeof err.detail === "string" && /^campaign_[a-z0-9_]+$/.test(err.detail)
    ? err.detail
    : undefined;
  return NextResponse.json({ error: fallback, ...(detail ? { detail } : {}) }, { status: err.status });
}
