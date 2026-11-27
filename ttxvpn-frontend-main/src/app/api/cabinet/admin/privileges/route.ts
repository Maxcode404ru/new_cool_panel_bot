import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { createAdminPrivilege, BackendError, type AdminPrivilegeInput } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let input: AdminPrivilegeInput;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof input.name !== "string" || !input.name.trim()) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await createAdminPrivilege(token, input);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "create_failed" }, { status });
  }
}
