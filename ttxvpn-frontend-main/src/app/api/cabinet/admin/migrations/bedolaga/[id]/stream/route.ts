import { NextResponse } from "next/server";
import { backendFetch } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { eventStreamResponse } from "@/lib/event-stream-relay";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id } = await params;

  try {
    const backendRes = await backendFetch(`/admin/migrations/bedolaga/${id}/stream`, { method: "GET", token, signal: request.signal });
    if (!backendRes.ok || !backendRes.body) {
      return NextResponse.json({ error: "stream_unavailable" }, { status: backendRes.status || 502 });
    }

    return eventStreamResponse(backendRes.body);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return NextResponse.json({ error: "stream_unavailable" }, { status: 502 });
  }
}
