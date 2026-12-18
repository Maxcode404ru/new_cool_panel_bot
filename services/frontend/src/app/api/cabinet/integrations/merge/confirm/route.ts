import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { cookies } from "next/headers";
import { confirmIntegrationMerge, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { MERGE_CHALLENGE_COOKIE, parseMergeChallengeCookie } from "@/lib/merge-challenge";
import { shouldKeepMergeChallenge } from "@/lib/merge-confirm-error";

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
    // A temporary subscription-delivery conflict may clear before the
    // challenge expires, so keep the cookie for a retry. Other stale/invalid
    // challenges can never succeed again and are cleared.
    if (!shouldKeepMergeChallenge(status, detail)) {
      response.cookies.delete(MERGE_CHALLENGE_COOKIE);
    }
    return response;
  }
}
