import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  SUBSCRIPTION_ABUSE_STATUSES,
  fetchAdminSubscriptionAbuse,
} from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const url = new URL(request.url);
  const status = url.searchParams.get("status_filter") ?? undefined;
  if (status !== undefined && !(SUBSCRIPTION_ABUSE_STATUSES as readonly string[]).includes(status)) {
    return NextResponse.json({ error: "invalid_abuse_status" }, { status: 422 });
  }
  const page = Math.max(1, Math.floor(Number(url.searchParams.get("page") ?? 1)) || 1);
  const pageSize = Math.min(100, Math.max(1, Math.floor(Number(url.searchParams.get("page_size") ?? 20)) || 20));

  try {
    return NextResponse.json(
      await fetchAdminSubscriptionAbuse(auth.token, { status, page, pageSize })
    );
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    const statusCode = error instanceof BackendError ? error.status : 502;
    return apiErrorResponse(error, { error: "subscription_abuse_unavailable" }, { status: statusCode });
  }
}
