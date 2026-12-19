import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchAdminAuthProviders, BackendError, BackendUnreachableError } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    const providers = await fetchAdminAuthProviders(token);
    return NextResponse.json(stripWriteOnlyFields(providers));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : err instanceof BackendUnreachableError ? 503 : 502;
    const detail = err instanceof BackendError ? safeAdminErrorDetail(err.detail) : undefined;
    return NextResponse.json({ error: "fetch_failed", detail }, { status });
  }
}
