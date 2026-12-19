import { NextResponse } from "next/server";
import { requireSession } from "@/lib/route-guard";
import { backendFetch } from "@/lib/api/client";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { isVersionedPlanIconUrl, planIconResponse } from "@/lib/plan-icon-response";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ id: string; locationId: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;

  const { id: rawPlanId, locationId: rawLocationId } = await params;
  const planId = Number(rawPlanId);
  const locationId = Number(rawLocationId);
  if (!Number.isSafeInteger(planId) || planId <= 0 || !Number.isSafeInteger(locationId) || locationId <= 0) {
    return new Response(null, { status: 400 });
  }

  try {
    const response = await backendFetch(`/plans/${planId}/locations/${locationId}/icon`, {
      method: "GET",
      token: auth.token,
    });
    return await planIconResponse(response, isVersionedPlanIconUrl(request.url));
  } catch (error) {
    const challengeResponse = turnstileErrorResponse(error);
    if (challengeResponse) return challengeResponse;
    return new Response(null, { status: 502 });
  }
}
