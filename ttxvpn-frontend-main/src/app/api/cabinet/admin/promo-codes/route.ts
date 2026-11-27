import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createAdminPromoCode, BackendError, type AdminPromoCodeInput } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { isValidAdminPromoCodeInput } from "@/lib/admin-promo-validation";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let input: AdminPromoCodeInput;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (!isValidAdminPromoCodeInput(input, false)) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await createAdminPromoCode(token, { ...input, code: input.code.toUpperCase() });
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "create_failed" }, { status });
  }
}
