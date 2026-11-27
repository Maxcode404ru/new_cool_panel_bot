import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createAdminPlan, BackendError, type AdminPlanInput } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { isValidAdminPlanInput } from "@/lib/admin-plan-validation";
import { adminPlanSaveError } from "@/lib/admin-plan-errors";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let input: AdminPlanInput;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (!isValidAdminPlanInput(input, false)) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await createAdminPlan(token, input);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const error = err instanceof BackendError ? adminPlanSaveError(err.status, err.detail) : null;
    return NextResponse.json({ error: error ?? "create_failed" }, { status });
  }
}
