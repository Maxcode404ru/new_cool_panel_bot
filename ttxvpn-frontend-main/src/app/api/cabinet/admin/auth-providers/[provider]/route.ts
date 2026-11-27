import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  updateAdminAuthProvider,
  isSoleLoginLockoutDetail,
  BackendError,
  BackendUnreachableError,
  type AdminProviderUpdateInput,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function PATCH(request: Request, { params }: { params: Promise<{ provider: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { provider } = await params;

  let input: AdminProviderUpdateInput;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await updateAdminAuthProvider(token, provider, input);
    return NextResponse.json(stripWriteOnlyFields(result));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      if (isSoleLoginLockoutDetail(err.detail)) {
        return NextResponse.json(
          { error: "sole_login_lockout_confirmation_required", sole_login_users_count: err.detail.sole_login_users_count },
          { status: 409 }
        );
      }
      const detail = safeAdminErrorDetail(err.detail);
      return NextResponse.json({ error: detail ?? "update_failed", detail }, { status: err.status });
    }
    const status = err instanceof BackendUnreachableError ? 503 : 502;
    return NextResponse.json({ error: "update_failed" }, { status });
  }
}
