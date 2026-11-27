import { NextResponse } from "next/server";
import { BackendError, checkAdminPayment, checkMePayment } from "@/lib/api";
import { ADMIN_PERMISSION, hasPermission } from "@/lib/permissions";
import { requireSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { parsePaymentUuid } from "@/lib/payment-page";

export const dynamic = "force-dynamic";

export async function POST(_request: Request, { params }: { params: Promise<{ paymentUuid: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;

  // Numeric IDs and malformed values look exactly like a missing payment.
  const paymentUuid = parsePaymentUuid((await params).paymentUuid);
  if (paymentUuid === null) return NextResponse.json({ error: "payment_not_found" }, { status: 404 });

  try {
    const isAdmin = hasPermission(auth.session.permissions, ADMIN_PERMISSION);
    const result = isAdmin
      ? await checkAdminPayment(auth.token, paymentUuid)
      : await checkMePayment(auth.token, paymentUuid);
    return NextResponse.json(result, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    const status = error instanceof BackendError ? error.status : 502;
    return NextResponse.json({ error: "payment_check_failed" }, { status });
  }
}
