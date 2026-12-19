import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { renameDevice, deleteDevice, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

const HWID_RE = /^[a-zA-Z0-9_:-]{1,128}$/;

export async function PATCH(request: Request, { params }: { params: Promise<{ hwid: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let alias: unknown;
  try {
    const body = await request.json();
    alias = body?.alias;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (typeof alias !== "string" || alias.length > 64) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  const { hwid } = await params;
  if (!HWID_RE.test(hwid)) {
    return NextResponse.json({ error: "invalid_hwid" }, { status: 400 });
  }
  try {
    const result = await renameDevice(token, hwid, alias);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "rename_failed" }, { status });
  }
}

export async function DELETE(_request: Request, { params }: { params: Promise<{ hwid: string }> }) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { hwid } = await params;
  if (!HWID_RE.test(hwid)) {
    return NextResponse.json({ error: "invalid_hwid" }, { status: 400 });
  }
  try {
    const result = await deleteDevice(token, hwid);
    return NextResponse.json({ ok: true, already_absent: result.already_absent });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "delete_failed" }, { status });
  }
}
