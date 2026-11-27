import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { BackendError, BackendUnreachableError, fetchAdminRemnawaveSettings, updateAdminRemnawaveSettings, type AdminRemnawaveSettingsUpdate } from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

function backendErrorResponse(err: unknown, fallback: string): NextResponse {
  const status = err instanceof BackendError ? err.status : err instanceof BackendUnreachableError ? 503 : 502;
  const detail = err instanceof BackendError ? safeAdminErrorDetail(err.detail) : undefined;
  return NextResponse.json({ error: fallback, detail }, { status });
}

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(stripWriteOnlyFields(await fetchAdminRemnawaveSettings(auth.token)));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return backendErrorResponse(err, "settings_fetch_failed");
  }
}

export async function PATCH(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let body: AdminRemnawaveSettingsUpdate;
  try {
    const parsed: unknown = await request.json();
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    body = parsed as AdminRemnawaveSettingsUpdate;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  for (const field of ["subscription_page_id", "remnawave_url", "api_key"] as const) {
    const value = body[field];
    if (value !== undefined && value !== null && typeof value !== "string") {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
  }

  try {
    return NextResponse.json(stripWriteOnlyFields(await updateAdminRemnawaveSettings(auth.token, body)));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return backendErrorResponse(err, "settings_update_failed");
  }
}
