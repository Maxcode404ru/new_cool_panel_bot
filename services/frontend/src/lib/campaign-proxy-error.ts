import { NextResponse } from "next/server";
import { BackendError } from "@/lib/api";
import { safeCampaignDetail } from "@/lib/campaign-errors";

export function campaignProxyError(err: unknown, fallback: string): NextResponse {
  if (!(err instanceof BackendError)) {
    return NextResponse.json({ error: fallback }, { status: 502 });
  }

  const detail = safeCampaignDetail(err.detail);
  return NextResponse.json({ error: fallback, ...(detail ? { detail } : {}) }, { status: err.status });
}
