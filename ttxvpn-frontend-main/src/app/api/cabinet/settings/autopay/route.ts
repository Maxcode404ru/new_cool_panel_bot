import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { updateAutopayEnabled, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function PATCH(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let enabled: unknown;
  try {
    const body = await request.json();
    enabled = body?.autopay_enabled;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof enabled !== "boolean") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await updateAutopayEnabled(token, enabled);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "update_failed" }, { status });
  }
}
