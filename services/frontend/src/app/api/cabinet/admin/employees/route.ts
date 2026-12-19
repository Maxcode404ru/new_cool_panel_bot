import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createAdminEmployee, fetchAdminEmployees } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { parseEmployeeCreateInput } from "@/lib/admin-employees";
import { employeeProxyError } from "@/lib/employee-proxy-error";

export const dynamic = "force-dynamic";

// GET /api/cabinet/admin/employees → GET /api/admin/employees
export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(await fetchAdminEmployees(auth.token));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return employeeProxyError(err, "employee_list_failed");
  }
}

// POST /api/cabinet/admin/employees → POST /api/admin/employees
export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const body: unknown = await request.json().catch(() => undefined);
  const parsed = parseEmployeeCreateInput(body);
  if ("error" in parsed) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(await createAdminEmployee(auth.token, parsed.input), { status: 201 });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return employeeProxyError(err, "employee_create_failed");
  }
}
