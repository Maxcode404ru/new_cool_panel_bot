import { paymentCooldownResponse } from "@/lib/payment-cooldown-response";
import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { checkPayment, BackendError } from "@/lib/api";
import { isPaymentProvider } from "@/lib/payment-providers";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(_request: Request, { params }: { params: Promise<{ provider: string; paymentId: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { provider, paymentId: paymentIdParam } = await params;
  if (!isPaymentProvider(provider)) {
    return NextResponse.json({ error: "invalid_provider" }, { status: 400 });
  }
  const paymentId = Number(paymentIdParam);
  if (!Number.isSafeInteger(paymentId) || paymentId <= 0) {
    return NextResponse.json({ error: "invalid_payment_id" }, { status: 400 });
  }

  try {
    const result = await checkPayment(token, provider, paymentId);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const cooldown = paymentCooldownResponse(err);
    if (cooldown) return cooldown;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "check_failed" }, { status });
  }
}
