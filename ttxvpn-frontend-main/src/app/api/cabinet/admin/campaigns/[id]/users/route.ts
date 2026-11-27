import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchAdminCampaignUsers, BackendError } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { id: idParam } = await params;
  const id = Number(idParam);
  if (!Number.isInteger(id) || id < 1) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  const query = new URL(request.url).searchParams;
  const page = Number(query.get("page") ?? "1");
  const pageSize = Number(query.get("page_size") ?? "10");
  if (!Number.isInteger(page) || page < 1 || !Number.isInteger(pageSize) || pageSize < 1 || pageSize > 100) {
    return NextResponse.json({ error: "invalid_pagination" }, { status: 400 });
  }

  try {
    return NextResponse.json(await fetchAdminCampaignUsers(auth.token, id, page, pageSize));
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "campaign_users_failed" }, { status });
  }
}
