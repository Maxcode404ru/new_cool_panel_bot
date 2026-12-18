import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  fetchAdminInformationVisibility,
  updateAdminInformationVisibility,
} from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

function errorResponse(error: unknown): NextResponse {
  const status = error instanceof BackendError ? error.status : 502;
  const detail = error instanceof BackendError && typeof error.detail === "string" ? error.detail : "settings_unavailable";
  return NextResponse.json({ error: detail }, { status });
}

export async function GET() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  try {
    return NextResponse.json(await fetchAdminInformationVisibility(token));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}

export async function PATCH(request: Request) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }
  try {
    return NextResponse.json(await updateAdminInformationVisibility(token, body as Record<string, unknown>));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}
