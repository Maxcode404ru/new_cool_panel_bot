import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createAdminCampaign, fetchAdminCampaigns, type CampaignBonus } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { campaignProxyError } from "@/lib/campaign-proxy-error";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    return NextResponse.json(await fetchAdminCampaigns(token));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return campaignProxyError(err, "campaign_list_failed");
  }
}

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let input: { name?: unknown; label?: unknown; bonuses?: unknown };
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (
    typeof input.name !== "string" ||
    !input.name.trim() ||
    typeof input.label !== "string" ||
    !Array.isArray(input.bonuses)
  ) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await createAdminCampaign(token, {
      name: input.name.trim(),
      label: input.label.trim(),
      bonuses: input.bonuses as CampaignBonus[],
    });
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return campaignProxyError(err, "campaign_create_failed");
  }
}
