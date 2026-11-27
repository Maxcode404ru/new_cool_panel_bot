import { NextResponse } from "next/server";
import { BackendError, fetchAdminPayment, fetchMePayment } from "@/lib/api";
import { ADMIN_PERMISSION, hasPermission } from "@/lib/permissions";
import { requireSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { parsePaymentUuid } from "@/lib/payment-page";
import { ownerPaymentDetail } from "@/lib/payment-response";

export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: Promise<{ paymentUuid: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;

  // Numeric IDs and malformed values look exactly like a missing payment.
  const paymentUuid = parsePaymentUuid((await params).paymentUuid);
  if (paymentUuid === null) return NextResponse.json({ error: "payment_not_found" }, { status: 404 });

  try {
    const isAdmin = hasPermission(auth.session.permissions, ADMIN_PERMISSION);
    const payment = isAdmin
      ? await fetchAdminPayment(auth.token, paymentUuid)
      : ownerPaymentDetail(await fetchMePayment(auth.token, paymentUuid));
    return NextResponse.json(payment, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    const status = error instanceof BackendError ? error.status : 502;
    return NextResponse.json({ error: status === 404 ? "payment_not_found" : "payment_unavailable" }, { status });
  }
}
