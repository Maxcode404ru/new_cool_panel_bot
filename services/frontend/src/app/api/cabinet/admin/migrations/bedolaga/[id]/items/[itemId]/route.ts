import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  resolveMigrationConflictItem,
  BackendError,
  type MigrationConflictResolutionInput,
} from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function PATCH(
  request: Request,
  { params }: { params: Promise<{ id: string; itemId: string }> }
) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id, itemId } = await params;

  let input: { conflict_resolution: MigrationConflictResolutionInput };
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const item = await resolveMigrationConflictItem(
      token,
      Number(id),
      Number(itemId),
      input.conflict_resolution
    );
    return NextResponse.json(item);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    if (err instanceof BackendError) {
      const detail = typeof err.detail === "string" ? err.detail : "resolve_failed";
      return NextResponse.json({ error: detail }, { status: err.status });
    }
    return NextResponse.json({ error: "resolve_failed" }, { status: 502 });
  }
}
