import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { updateMigrationConfig, BackendError, type MigrationConfig } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id } = await params;

  let input: MigrationConfig;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const session = await updateMigrationConfig(token, Number(id), input);
    return NextResponse.json(session);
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
