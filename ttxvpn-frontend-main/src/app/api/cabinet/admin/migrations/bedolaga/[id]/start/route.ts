import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { startMigration, isValidationFailedDetail, BackendError } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id } = await params;

  try {
    const session = await startMigration(token, Number(id));
    return NextResponse.json(session);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      if (isValidationFailedDetail(err.detail)) {
        return NextResponse.json(
          { error: "validation_failed", reasons: err.detail.reasons },
          { status: 409 }
        );
      }
      const detail = typeof err.detail === "string" ? err.detail : "start_failed";
      return NextResponse.json({ error: detail }, { status: err.status });
    }
    return NextResponse.json({ error: "start_failed" }, { status: 502 });
  }
}
