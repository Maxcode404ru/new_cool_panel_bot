import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { BackendError, BackendUnreachableError, fetchAdminRemnawaveSubscriptionPages } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(await fetchAdminRemnawaveSubscriptionPages(auth.token));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : err instanceof BackendUnreachableError ? "Remnawave unavailable" : undefined;
    return NextResponse.json({ error: "subscription_pages_fetch_failed", detail }, { status });
  }
}
