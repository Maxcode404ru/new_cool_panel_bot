import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchMigrationSession, BackendError } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id } = await params;

  try {
    const session = await fetchMigrationSession(token, Number(id));
    return NextResponse.json(session);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "fetch_failed" }, { status });
  }
}
