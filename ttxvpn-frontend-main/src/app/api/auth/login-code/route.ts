import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createTelegramLoginCode, BackendError } from "@/lib/api";
import { retryAfterHeaders } from "@/lib/response-status";
import { CAMPAIGN_COOKIE_NAME } from "@/lib/session";
import { normalizeCampaignLabel } from "@/lib/campaign-attribution";

export const dynamic = "force-dynamic";

export async function POST() {
  try {
    const campaignLabel = normalizeCampaignLabel((await cookies()).get(CAMPAIGN_COOKIE_NAME)?.value) ?? undefined;
    const data = await createTelegramLoginCode(campaignLabel);
    return NextResponse.json(data);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const headers = err instanceof BackendError ? retryAfterHeaders(err.retryAfterSeconds) : undefined;
    return NextResponse.json({ error: "login_code_init_failed" }, { status, headers });
  }
}
