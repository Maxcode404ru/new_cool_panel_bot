import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { cookies } from "next/headers";
import { confirmIntegrationMerge, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { MERGE_CHALLENGE_COOKIE, parseMergeChallengeCookie } from "@/lib/merge-challenge";

export const dynamic = "force-dynamic";

export async function POST() {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const cookieStore = await cookies();
  const pending = parseMergeChallengeCookie(cookieStore.get(MERGE_CHALLENGE_COOKIE)?.value);
  if (!pending) {
    return NextResponse.json({ error: "no_pending_merge" }, { status: 400 });
  }

  try {
    const result = await confirmIntegrationMerge(token, pending.token);
    const response = NextResponse.json(result);
    response.cookies.delete(MERGE_CHALLENGE_COOKIE);
    return response;
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError && typeof err.detail === "string" ? err.detail : "merge_failed";
    const response = NextResponse.json({ error: detail }, { status });
    // A stale/expired/invalid challenge can never succeed on retry — clear it
    // so the profile page stops showing the confirmation modal.
    response.cookies.delete(MERGE_CHALLENGE_COOKIE);
    return response;
  }
}
