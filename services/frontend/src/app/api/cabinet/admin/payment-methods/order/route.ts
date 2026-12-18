import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  BackendUnreachableError,
  reorderAdminPaymentMethods,
  type AdminPaymentMethodOrderInput,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

function errorResponse(error: unknown): NextResponse {
  const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
  const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
  return NextResponse.json({ error: "order_failed", detail }, { status });
}

export async function PATCH(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let input: AdminPaymentMethodOrderInput;
  try {
    const body: unknown = await request.json();
    const methodIds = body && typeof body === "object" && !Array.isArray(body)
      ? (body as { method_ids?: unknown }).method_ids
      : undefined;
    if (
      !body ||
      typeof body !== "object" ||
      Array.isArray(body) ||
      !Array.isArray(methodIds) ||
      !methodIds.every((id: unknown) => typeof id === "number" && Number.isInteger(id) && id > 0)
    ) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    input = body as AdminPaymentMethodOrderInput;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(await reorderAdminPaymentMethods(auth.token, input));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}
