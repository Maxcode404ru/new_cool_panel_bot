import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { closeSupportTicket, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function POST(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id) || id <= 0) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  try {
    const result = await closeSupportTicket(token, id);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    const errorNumber = err instanceof BackendError ? err.errorNumber : undefined;
    return apiErrorResponse(
      err,
      { error: "close_failed", detail, ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}
