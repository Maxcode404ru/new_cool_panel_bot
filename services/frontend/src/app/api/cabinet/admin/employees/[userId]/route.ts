import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { deleteAdminEmployee, updateAdminEmployee } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { parseEmployeeUpdateInput } from "@/lib/admin-employees";
import { employeeProxyError } from "@/lib/employee-proxy-error";

export const dynamic = "force-dynamic";

function parseUserId(value: string): number | null {
  if (!/^\d+$/.test(value)) return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : null;
}

// PATCH /api/cabinet/admin/employees/{user_id} → PATCH /api/admin/employees/{user_id}
export async function PATCH(request: Request, { params }: { params: Promise<{ userId: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { userId: rawUserId } = await params;
  const userId = parseUserId(rawUserId);
  if (userId === null) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  const body: unknown = await request.json().catch(() => undefined);
  const parsed = parseEmployeeUpdateInput(body);
  if ("error" in parsed) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(await updateAdminEmployee(auth.token, userId, parsed.input));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return employeeProxyError(err, "employee_update_failed");
  }
}

// DELETE /api/cabinet/admin/employees/{user_id} → DELETE /api/admin/employees/{user_id}
export async function DELETE(_request: Request, { params }: { params: Promise<{ userId: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { userId: rawUserId } = await params;
  const userId = parseUserId(rawUserId);
  if (userId === null) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  try {
    return NextResponse.json(await deleteAdminEmployee(auth.token, userId));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return employeeProxyError(err, "employee_delete_failed");
  }
}
