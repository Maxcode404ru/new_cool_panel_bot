import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import {
  BackendError,
  BackendUnreachableError,
  fetchAdminUserReferralSettings,
  updateAdminUserReferralSettings,
} from "@/lib/api";
import { safeAdminErrorDetail } from "@/lib/admin-settings-errors";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

const REFERRAL_FIELDS = [
  "cashback_percent",
  "bonus_min_topup",
  "referrer_bonus",
  "referred_bonus",
] as const;

type ReferralField = (typeof REFERRAL_FIELDS)[number];

function parseUserId(value: string): number | null {
  const id = Number(value);
  return Number.isInteger(id) && id > 0 ? id : null;
}

function errorResponse(error: unknown): NextResponse {
  const status = error instanceof BackendError
    ? error.status
    : error instanceof BackendUnreachableError
      ? 503
      : 502;
  const detail = error instanceof BackendError ? safeAdminErrorDetail(error.detail) : undefined;
  return NextResponse.json({ error: "user_referral_settings_request_failed", detail }, { status });
}

function pickReferralFields(body: unknown): Record<string, number | null> | null {
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;

  const payload: Record<string, number | null> = {};
  for (const field of REFERRAL_FIELDS) {
    if (!(field in body)) continue;
    const value = (body as Record<ReferralField, unknown>)[field];
    if (value !== null && (typeof value !== "number" || !Number.isFinite(value))) return null;
    payload[field] = value;
  }
  return payload;
}

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const id = parseUserId((await params).id);
  if (id === null) return NextResponse.json({ error: "invalid_id" }, { status: 400 });

  try {
    return NextResponse.json(await fetchAdminUserReferralSettings(auth.token, id));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}

export async function PATCH(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const id = parseUserId((await params).id);
  if (id === null) return NextResponse.json({ error: "invalid_id" }, { status: 400 });

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  const payload = pickReferralFields(body);
  if (payload === null || Object.keys(payload).length === 0) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    return NextResponse.json(await updateAdminUserReferralSettings(auth.token, id, payload));
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    return errorResponse(error);
  }
}
