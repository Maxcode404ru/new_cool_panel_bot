import { paymentCooldownResponse } from "@/lib/payment-cooldown-response";
import { NextResponse } from "next/server";
import { requireSession } from "@/lib/route-guard";
import { purchaseRollyPay, BackendError } from "@/lib/api";
import { parseRollyPayPurchaseInput, safeRollyPayPaymentError } from "@/lib/rollypay-payment";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const input = parseRollyPayPurchaseInput(await request.json().catch(() => null));
  if (!input) return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  try {
    return NextResponse.json(await purchaseRollyPay(auth.token, input));
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    const cooldown = paymentCooldownResponse(error);
    if (cooldown) return cooldown;
    const errorNumber = error instanceof BackendError ? error.errorNumber : null;
    return apiErrorResponse(
      error,
      {
        error: "purchase_failed",
        detail: error instanceof BackendError ? safeRollyPayPaymentError(error.detail) : undefined,
        ...(errorNumber ? { error_number: errorNumber } : {}),
      },
      { status: error instanceof BackendError ? error.status : 502 },
    );
  }
}
