import { NextResponse } from "next/server";
import { BackendError, BackendUnreachableError, uploadAdminBrandingLogo } from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

export const dynamic = "force-dynamic";

const MAX_LOGO_BYTES = 5 * 1024 * 1024;
const ALLOWED_LOGO_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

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
  const name = form.get("name");
  if (!(file instanceof File) || typeof name !== "string") {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  if (file.size > MAX_LOGO_BYTES) {
    return NextResponse.json({ error: "logo_file_too_large" }, { status: 413 });
  }
  if (!ALLOWED_LOGO_TYPES.has(file.type)) {
    return NextResponse.json({ error: "unsupported_logo_image" }, { status: 422 });
  }

  try {
    const settings = await uploadAdminBrandingLogo(auth.token, file, name);
    return NextResponse.json(settings, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
    const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
    return NextResponse.json({ error: "branding_logo_upload_failed", detail }, { status });
  }
}
