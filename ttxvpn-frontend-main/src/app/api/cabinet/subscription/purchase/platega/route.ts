import { paymentCooldownResponse } from "@/lib/payment-cooldown-response";
import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { purchasePlatega, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: { plan_id?: unknown; period_id?: unknown; method_id?: unknown; device_addon_quantity?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof body.plan_id !== "number" || typeof body.period_id !== "number") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (body.method_id !== undefined && (typeof body.method_id !== "number" || !Number.isSafeInteger(body.method_id) || body.method_id <= 0)) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (
    body.device_addon_quantity !== undefined &&
    (typeof body.device_addon_quantity !== "number" || !Number.isInteger(body.device_addon_quantity) || body.device_addon_quantity < 0)
  ) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await purchasePlatega(token, {
      plan_id: body.plan_id,
      period_id: body.period_id,
      method_id: body.method_id as number | undefined,
      device_addon_quantity: body.device_addon_quantity,
    });
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const cooldown = paymentCooldownResponse(err);
    if (cooldown) return cooldown;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    const errorNumber = err instanceof BackendError ? err.errorNumber : undefined;
    return apiErrorResponse(
      err,
      { error: "purchase_failed", detail, ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}
