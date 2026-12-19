import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchMigrationItems, BackendError, type MigrationItemStatus } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  const { id } = await params;

  const url = new URL(request.url);
  const statusFilter = url.searchParams.get("status_filter") as MigrationItemStatus | null;
  const limit = url.searchParams.get("limit");
  const offset = url.searchParams.get("offset");

  try {
    const items = await fetchMigrationItems(token, Number(id), {
      statusFilter: statusFilter ?? undefined,
      limit: limit ? Number(limit) : undefined,
      offset: offset ? Number(offset) : undefined,
    });
    return NextResponse.json(items);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "fetch_failed" }, { status });
  }
}
