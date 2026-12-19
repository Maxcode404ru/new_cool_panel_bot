import { NextResponse } from "next/server";
import { requireSession } from "@/lib/route-guard";
import { backendFetch } from "@/lib/api/client";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { isVersionedPlanIconUrl, planIconResponse } from "@/lib/plan-icon-response";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;

  const { id: rawId } = await params;
  const id = Number(rawId);
  if (!Number.isSafeInteger(id) || id <= 0) return new Response(null, { status: 400 });

  try {
    const response = await backendFetch(`/plans/${id}/icon`, { method: "GET", token: auth.token });
    return await planIconResponse(response, isVersionedPlanIconUrl(request.url));
  } catch (error) {
    const challengeResponse = turnstileErrorResponse(error);
    if (challengeResponse) return challengeResponse;
    return new Response(null, { status: 502 });
  }
}
