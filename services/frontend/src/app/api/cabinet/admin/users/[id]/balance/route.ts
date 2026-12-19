import { NextResponse } from "next/server";
import { BackendError, fetchAdminUserBalance, type AdminBalanceFilter } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

export const dynamic = "force-dynamic";

const FILTERS = new Set<AdminBalanceFilter>(["all", "confirmed", "cancelled", "processing"]);

function parsePositiveInt(value: string | null, fallback: number): number {
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : fallback;
}

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const id = Number((await params).id);
  if (!Number.isSafeInteger(id) || id <= 0) return NextResponse.json({ error: "invalid_id" }, { status: 400 });

  const url = new URL(request.url);
  const requestedFilter = url.searchParams.get("status") ?? "all";
  const status = FILTERS.has(requestedFilter as AdminBalanceFilter) ? requestedFilter as AdminBalanceFilter : "all";
  try {
    const result = await fetchAdminUserBalance(auth.token, id, {
      status,
      page: parsePositiveInt(url.searchParams.get("page"), 1),
      pageSize: Math.min(parsePositiveInt(url.searchParams.get("page_size"), 20), 100),
    });
    return NextResponse.json(result, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    const code = error instanceof BackendError ? error.status : 502;
    return NextResponse.json({ error: "user_balance_history_unavailable" }, { status: code });
  }
}
