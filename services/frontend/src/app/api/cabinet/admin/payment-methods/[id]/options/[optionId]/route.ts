import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { updateAdminPaymentMethodOption, BackendError, type AdminPaymentMethodOptionUpdateInput } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string; optionId: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id, optionId } = await params;
  const methodId = Number(id);
  const optId = Number(optionId);
  if (!Number.isInteger(methodId) || !Number.isInteger(optId)) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let input: AdminPaymentMethodOptionUpdateInput;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await updateAdminPaymentMethodOption(token, methodId, optId, input);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      const detail = typeof err.detail === "string" ? err.detail : "update_failed";
      return NextResponse.json({ error: detail }, { status: err.status });
    }
    return NextResponse.json({ error: "update_failed" }, { status: 502 });
  }
}
