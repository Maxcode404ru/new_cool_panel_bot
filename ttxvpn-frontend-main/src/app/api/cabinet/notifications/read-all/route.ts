import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { markNotificationsRead, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const url = new URL(request.url);
  const ticketIdParam = url.searchParams.get("ticket_id");
  const ticketId = ticketIdParam !== null ? Number(ticketIdParam) : undefined;
  if (ticketIdParam !== null && (!Number.isInteger(ticketId) || (ticketId as number) <= 0)) {
    return NextResponse.json({ error: "invalid_ticket_id" }, { status: 400 });
  }

  try {
    const result = await markNotificationsRead(token, ticketId);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "mark_read_failed" }, { status });
  }
}
