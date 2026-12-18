import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { applyPromoCode, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";
import { ACCOUNT_CHANGED_RETRY_DETAIL, isAccountChangedRetry } from "@/lib/payment-errors";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: { code?: unknown; confirm?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof body.code !== "string" || !body.code.trim()) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (body.confirm !== undefined && typeof body.confirm !== "boolean") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await applyPromoCode(token, body.code.trim(), body.confirm === true);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const errorNumber = err instanceof BackendError ? err.errorNumber : undefined;
    const detail = isAccountChangedRetry(status, err instanceof BackendError ? err.detail : undefined)
      ? ACCOUNT_CHANGED_RETRY_DETAIL
      : undefined;
    return apiErrorResponse(
      err,
      { error: "apply_failed", ...(detail ? { detail } : {}), ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}
