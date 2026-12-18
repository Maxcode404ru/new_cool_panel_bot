import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchSupportTickets, createSupportTicket, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    const result = await fetchSupportTickets(token);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const errorNumber = err instanceof BackendError ? err.errorNumber : undefined;
    return apiErrorResponse(
      err,
      { error: "fetch_failed", ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: { category?: unknown; text?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof body.category !== "string" || !body.category || body.category.length > 32) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof body.text !== "string" || !body.text.trim() || body.text.length > 2000) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await createSupportTicket(token, { category: body.category, text: body.text });
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    const errorNumber = err instanceof BackendError ? err.errorNumber : undefined;
    return apiErrorResponse(
      err,
      { error: "create_failed", detail, ...(errorNumber ? { error_number: errorNumber } : {}) },
      { status }
    );
  }
}
