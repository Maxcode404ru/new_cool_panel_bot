import { NextResponse } from "next/server";
import { BackendError, BackendUnreachableError, uploadAdminBrandingFont } from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

export const dynamic = "force-dynamic";

const MAX_FONT_BYTES = 2 * 1024 * 1024;
const ALLOWED_FONT_TYPES = new Set(["font/woff2", "application/font-woff2", "application/octet-stream"]);

export async function POST(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  const file = form.get("file");
  if (!(file instanceof File)) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (file.size > MAX_FONT_BYTES) {
    return NextResponse.json({ error: "font_file_too_large" }, { status: 413 });
  }
  if (file.type && !ALLOWED_FONT_TYPES.has(file.type)) {
    return NextResponse.json({ error: "unsupported_font_format" }, { status: 422 });
  }

  try {
    const settings = await uploadAdminBrandingFont(auth.token, file);
    return NextResponse.json(settings, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
    const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
    return NextResponse.json({ error: "branding_font_upload_failed", detail }, { status });
  }
}
