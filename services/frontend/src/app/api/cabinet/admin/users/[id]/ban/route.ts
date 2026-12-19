import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { setAdminUserBanned, BackendError } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id)) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let body: { banned?: unknown; reason?: unknown; until?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof body.banned !== "boolean") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (body.reason !== undefined && body.reason !== null && typeof body.reason !== "string") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (body.until !== undefined && body.until !== null && typeof body.until !== "string") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await setAdminUserBanned(token, id, body.banned, {
      reason: body.reason ?? undefined,
      until: body.until ?? undefined,
    });
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    return NextResponse.json({ error: "ban_failed", detail }, { status });
  }
}
