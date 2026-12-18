import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { deleteAdminCampaign, updateAdminCampaign, type AdminCampaignUpdateInput, type CampaignBonus } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { campaignProxyError } from "@/lib/campaign-proxy-error";

export const dynamic = "force-dynamic";

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id) || id < 1) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let input: Record<string, unknown>;
  try {
    const body: unknown = await request.json();
    if (!body || typeof body !== "object" || Array.isArray(body)) throw new Error("invalid");
    input = body as Record<string, unknown>;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  if (Object.hasOwn(input, "label")) {
    return NextResponse.json({ error: "campaign_label_immutable" }, { status: 422 });
  }
  const patch: AdminCampaignUpdateInput = {};
  if (Object.hasOwn(input, "name")) {
    if (typeof input.name !== "string" || !input.name.trim()) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    patch.name = input.name.trim();
  }
  if (Object.hasOwn(input, "bonuses")) {
    if (!Array.isArray(input.bonuses)) return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    patch.bonuses = input.bonuses as CampaignBonus[];
  }
  if (Object.keys(patch).length === 0) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await updateAdminCampaign(auth.token, id, patch);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return campaignProxyError(err, "campaign_update_failed");
  }
}

export async function DELETE(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id) || id < 1) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  try {
    await deleteAdminCampaign(token, id);
    return NextResponse.json({ ok: true });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return campaignProxyError(err, "campaign_delete_failed");
  }
}
