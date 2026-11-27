import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { updateAdminUserTrafficLimit, BackendError, type AdminLimitMode } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

const MODES: AdminLimitMode[] = ["add", "deduct", "set"];

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id)) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let body: { mode?: unknown; value_bytes?: unknown; permanent?: unknown };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (
    typeof body.mode !== "string" ||
    !MODES.includes(body.mode as AdminLimitMode) ||
    typeof body.value_bytes !== "number" ||
    typeof body.permanent !== "boolean"
  ) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await updateAdminUserTrafficLimit(token, id, {
      mode: body.mode as AdminLimitMode,
      value_bytes: body.value_bytes,
      permanent: body.permanent,
    });
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "update_failed" }, { status });
  }
}
