import "server-only";
import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { SESSION_COOKIE_NAME, verifySession, type SessionPayload } from "@/lib/session";
import { hasPermission, ADMIN_PERMISSION } from "@/lib/permissions";

export type CabinetSession = { token: string; session: SessionPayload };

export async function requireSession(): Promise<CabinetSession | NextResponse> {
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  const session = await verifySession(token);
  if (!session) {
    return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  }
  return { token, session };
}

export async function requireAdminSession(): Promise<CabinetSession | NextResponse> {
  const result = await requireSession();
  if (result instanceof NextResponse) return result;
  if (!hasPermission(result.session.permissions, ADMIN_PERMISSION)) {
    return NextResponse.json({ error: "forbidden" }, { status: 403 });
  }
  return result;
}
