import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchAdminCampaignStatistics, BackendError, type AdminCampaignRange } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

const RANGES = new Set<AdminCampaignRange>(["today", "week", "month", "all", "custom"]);
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id) || id < 1) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  const query = new URL(request.url).searchParams;
  const range = query.get("range") ?? "all";
  const timeZone = query.get("time_zone") ?? "UTC";
  const startDate = query.get("start_date") ?? undefined;
  const endDate = query.get("end_date") ?? undefined;
  if (!RANGES.has(range as AdminCampaignRange) || !timeZone || timeZone.length > 100) {
    return NextResponse.json({ error: "invalid_query" }, { status: 400 });
  }
  if (range === "custom" && (!startDate || !endDate || !ISO_DATE.test(startDate) || !ISO_DATE.test(endDate) || startDate > endDate)) {
    return NextResponse.json({ error: "invalid_date_range" }, { status: 400 });
  }

  try {
    const stats = await fetchAdminCampaignStatistics(auth.token, id, {
      range: range as AdminCampaignRange,
      timeZone,
      startDate,
      endDate,
    });
    return NextResponse.json(stats);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "campaign_statistics_failed" }, { status });
  }
}
