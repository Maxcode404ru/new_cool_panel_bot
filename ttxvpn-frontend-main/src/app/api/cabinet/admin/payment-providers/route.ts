import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { BackendError, BackendUnreachableError, fetchAdminPaymentProviders } from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

function errorResponse(error: unknown): NextResponse {
  const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
  const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
  return NextResponse.json({ error: "payment_providers_request_failed", detail }, { status });
}

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(stripWriteOnlyFields(await fetchAdminPaymentProviders(auth.token)));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}
