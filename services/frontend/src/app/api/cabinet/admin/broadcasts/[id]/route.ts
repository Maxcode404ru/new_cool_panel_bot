import { NextResponse } from "next/server";
import { revalidateTag } from "next/cache";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  updateAdminBroadcast,
  deleteAdminBroadcast,
  BackendError,
  NEWS_CACHE_TAG,
  type AdminBroadcastPatch,
} from "@/lib/api";
import { broadcastErrorBody } from "@/lib/broadcast-edit";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

const PATCH_FIELDS = ["body_markdown", "media_asset_id", "target_category", "target_ref_id", "silent", "scheduled_at"] as const;

async function parseId(params: Promise<{ id: string }>): Promise<number | null> {
  const id = Number((await params).id);
  return Number.isInteger(id) && id > 0 ? id : null;
}

function errorResponse(err: unknown, fallback: string) {
  const turnstileResponse = turnstileErrorResponse(err);
  if (turnstileResponse) return turnstileResponse;
  if (err instanceof BackendError) {
    return NextResponse.json(broadcastErrorBody(err.detail, fallback), { status: err.status });
  }
  return NextResponse.json({ error: fallback }, { status: 502 });
}

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const id = await parseId(params);
  if (id === null) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  const patch: AdminBroadcastPatch = {};
  for (const field of PATCH_FIELDS) {
    if (field in body) Object.assign(patch, { [field]: (body as Record<string, unknown>)[field] });
  }

  try {
    const result = await updateAdminBroadcast(token, id, patch);
    revalidateTag(NEWS_CACHE_TAG, { expire: 0 });
    return NextResponse.json(result);
  } catch (err) {
    return errorResponse(err, "update_failed");
  }
}

export async function DELETE(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const id = await parseId(params);
  if (id === null) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  try {
    await deleteAdminBroadcast(token, id);
    revalidateTag(NEWS_CACHE_TAG, { expire: 0 });
    return new NextResponse(null, { status: 204 });
  } catch (err) {
    return errorResponse(err, "delete_failed");
  }
}
