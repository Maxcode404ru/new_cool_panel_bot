import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createAdminBroadcast, fetchAdminBroadcasts, BackendError, type AdminBroadcastInput } from "@/lib/api";
import { broadcastErrorBody } from "@/lib/broadcast-edit";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    return NextResponse.json(await fetchAdminBroadcasts(token));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "fetch_failed" }, { status });
  }
}

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let input: AdminBroadcastInput;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof input.body_markdown !== "string" || !input.body_markdown.trim()) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await createAdminBroadcast(token, input);
    return NextResponse.json(result, { status: 201 });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      return NextResponse.json(broadcastErrorBody(err.detail, "create_failed"), { status: err.status });
    }
    return NextResponse.json({ error: "create_failed" }, { status: 502 });
  }
}
