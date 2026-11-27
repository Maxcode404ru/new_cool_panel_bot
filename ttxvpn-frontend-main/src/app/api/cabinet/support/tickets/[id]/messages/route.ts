import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { addSupportTicketMessage, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { isSupportMultiImageEnabled } from "@/lib/support-config";
import { forwardSupportMessage } from "@/lib/support-proxy";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id) || id <= 0) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let incoming: FormData;
  try {
    incoming = await request.formData();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await forwardSupportMessage(
      incoming,
      isSupportMultiImageEnabled(),
      (form) => addSupportTicketMessage(token, id, form),
    );
    if (!result.ok) {
      return NextResponse.json({ error: result.error, detail: result.error }, { status: 400 });
    }
    return NextResponse.json(result.value);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    const errorNumber = err instanceof BackendError ? err.errorNumber : undefined;
    return apiErrorResponse(
      err,
      { error: "send_failed", detail, ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}
