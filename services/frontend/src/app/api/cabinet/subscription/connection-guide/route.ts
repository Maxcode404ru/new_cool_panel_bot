import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchConnectionGuide, BackendError, BackendUnreachableError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;

  const rawLocale = new URL(request.url).searchParams.get("locale");
  if (rawLocale !== null && rawLocale !== "ru" && rawLocale !== "en") {
    return NextResponse.json({ error: "invalid_locale" }, { status: 400 });
  }

  try {
    const guide = await fetchConnectionGuide(auth.token, rawLocale as "ru" | "en" | undefined);
    return NextResponse.json(guide);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : err instanceof BackendUnreachableError ? "Remnawave unavailable" : undefined;
    return NextResponse.json({ error: "connection_guide_failed", detail }, { status });
  }
}
