import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { changeReferralCode, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";
import { isValidCustomRefCode } from "@/lib/referral";

export const dynamic = "force-dynamic";

export async function PATCH(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const body: unknown = await request.json().catch(() => null);
  const code = body && typeof body === "object" && "code" in body && typeof body.code === "string" ? body.code : "";
  if (!isValidCustomRefCode(code)) {
    return NextResponse.json({ success: false, reason: "invalid_format" });
  }

  try {
    const result = await changeReferralCode(token, code);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ success: false, reason: "error" }, { status });
  }
}
