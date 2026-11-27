import { paymentCooldownResponse } from "@/lib/payment-cooldown-response";
import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { topupBalanceHeleket, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: { amount?: unknown; currency?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof body.amount !== "number" || body.amount <= 0) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (body.currency !== undefined && typeof body.currency !== "string") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await topupBalanceHeleket(token, {
      amount: body.amount,
      currency: body.currency,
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
      { error: "topup_failed", detail, ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}
