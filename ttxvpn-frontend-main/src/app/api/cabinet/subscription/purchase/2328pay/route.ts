import { paymentCooldownResponse } from "@/lib/payment-cooldown-response";
import { NextResponse } from "next/server";
import { requireSession } from "@/lib/route-guard";
import { purchasePayment2328, BackendError } from "@/lib/api";
import { parsePayment2328PurchaseInput, safePayment2328PaymentError } from "@/lib/2328pay-payment";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const input = parsePayment2328PurchaseInput(await request.json().catch(() => null));
  if (!input) return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  try {
    return NextResponse.json(await purchasePayment2328(auth.token, input));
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
        detail: error instanceof BackendError ? safePayment2328PaymentError(error.detail) : undefined,
        ...(errorNumber ? { error_number: errorNumber } : {}),
      },
      { status: error instanceof BackendError ? error.status : 502 },
    );
  }
}
