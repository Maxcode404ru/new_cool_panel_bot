import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  BackendUnreachableError,
  fetchAdminPaymentProvider,
  isAdminPaymentProvider,
  updateAdminPaymentProvider,
  type AdminPaymentProviderUpdateInput,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

function errorResponse(error: unknown): NextResponse {
  const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
  const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
  return NextResponse.json({ error: "payment_provider_request_failed", detail }, { status });
}

async function getProvider(params: Promise<{ provider: string }>): Promise<string> {
  return (await params).provider;
}

export async function GET(_request: Request, { params }: { params: Promise<{ provider: string }> }) {
  const provider = await getProvider(params);
  if (!isAdminPaymentProvider(provider)) {
    return NextResponse.json({ error: "unknown_payment_provider" }, { status: 404 });
  }
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    return NextResponse.json(stripWriteOnlyFields(await fetchAdminPaymentProvider(auth.token, provider)));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}

export async function PATCH(request: Request, { params }: { params: Promise<{ provider: string }> }) {
  const provider = await getProvider(params);
  if (!isAdminPaymentProvider(provider)) {
    return NextResponse.json({ error: "unknown_payment_provider" }, { status: 404 });
  }
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let input: AdminPaymentProviderUpdateInput;
  try {
    const body: unknown = await request.json();
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
    input = body as AdminPaymentProviderUpdateInput;
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(stripWriteOnlyFields(await updateAdminPaymentProvider(auth.token, provider, input)));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}
