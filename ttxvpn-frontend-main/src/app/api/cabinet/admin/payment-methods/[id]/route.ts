import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  BackendUnreachableError,
  deleteAdminPaymentMethod,
  updateAdminPaymentMethod,
  type AdminPaymentMethodUpdateInput,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function DELETE(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { id } = await params;
  const methodId = Number(id);
  if (!Number.isInteger(methodId)) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  try {
    await deleteAdminPaymentMethod(auth.token, methodId);
    return new NextResponse(null, { status: 204 });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      const detail = safeAdminErrorDetail(err.detail);
      return NextResponse.json({ error: detail ?? "delete_failed", detail }, { status: err.status });
    }
    const status = err instanceof BackendUnreachableError ? 503 : 502;
    return NextResponse.json({ error: "delete_failed" }, { status });
  }
}

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id } = await params;
  const methodId = Number(id);
  if (!Number.isInteger(methodId)) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let input: AdminPaymentMethodUpdateInput;
  try {
    const body: unknown = await request.json();
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    input = body as AdminPaymentMethodUpdateInput;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await updateAdminPaymentMethod(token, methodId, input);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      const detail = safeAdminErrorDetail(err.detail);
      return NextResponse.json({ error: detail ?? "update_failed", detail }, { status: err.status });
    }
    const status = err instanceof BackendUnreachableError ? 503 : 502;
    return NextResponse.json({ error: "update_failed" }, { status });
  }
}
