import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchAdminEmployeeRoles } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { employeeProxyError } from "@/lib/employee-proxy-error";

export const dynamic = "force-dynamic";

// GET /api/cabinet/admin/employees/roles → GET /api/admin/employees/roles
export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(await fetchAdminEmployeeRoles(auth.token));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    return employeeProxyError(err, "employee_roles_failed");
  }
}
