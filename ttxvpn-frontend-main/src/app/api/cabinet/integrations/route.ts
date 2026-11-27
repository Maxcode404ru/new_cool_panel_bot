import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchIntegrations, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET() {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    const integrations = await fetchIntegrations(token);
    return NextResponse.json(integrations);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "fetch_failed" }, { status });
  }
}
