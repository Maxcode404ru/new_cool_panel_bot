import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { applyBulkAction, BackendError, type BulkActionFilter, type BulkActionSpec } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: { filter?: BulkActionFilter; action?: BulkActionSpec };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (!body.filter || !body.action || typeof body.action.type !== "string") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await applyBulkAction(token, body.filter, body.action);
    return NextResponse.json(result, { status: 201 });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "apply_failed" }, { status });
  }
}
