import { NextResponse } from "next/server";
import { BackendError, fetchAdminTelegramCommunityOffer, updateAdminTelegramCommunityOffer } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import type { AdminTelegramCommunityOfferInput } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(await fetchAdminTelegramCommunityOffer(auth.token));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    return NextResponse.json({ error: "fetch_failed", ...(detail !== undefined ? { detail } : {}) }, { status });
  }
}

export async function PATCH(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let input: AdminTelegramCommunityOfferInput;
  try {
    const body: unknown = await request.json();
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    input = body as AdminTelegramCommunityOfferInput;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(await updateAdminTelegramCommunityOffer(auth.token, input));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    return NextResponse.json({ error: "update_failed", ...(detail !== undefined ? { detail } : {}) }, { status });
  }
}
