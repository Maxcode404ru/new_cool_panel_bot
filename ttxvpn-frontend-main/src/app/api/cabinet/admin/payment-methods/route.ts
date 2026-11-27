import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  BackendUnreachableError,
  createAdminPaymentMethod,
  fetchAdminPaymentMethods,
  type AdminPaymentMethodCreateInput,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

function errorResponse(error: unknown, fallback: string): NextResponse {
  const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
  const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
  return NextResponse.json({ error: fallback, detail }, { status });
}

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  try {
    const methods = await fetchAdminPaymentMethods(token);
    return NextResponse.json(methods);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(err, "fetch_failed");
  }
}

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let input: AdminPaymentMethodCreateInput;
  try {
    const body: unknown = await request.json();
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    input = body as AdminPaymentMethodCreateInput;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(await createAdminPaymentMethod(auth.token, input), { status: 201 });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(err, "create_failed");
  }
}
