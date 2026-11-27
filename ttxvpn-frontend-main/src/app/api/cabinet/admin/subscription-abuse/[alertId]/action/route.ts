import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { BackendError, actOnAdminSubscriptionAbuse } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { apiErrorResponse } from "@/lib/api-error-response";
import { parseSubscriptionAbuseActionBody } from "@/lib/subscription-abuse-action-input";

export const dynamic = "force-dynamic";

export async function POST(
  request: Request,
  { params }: { params: Promise<{ alertId: string }> }
) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const { alertId: rawAlertId } = await params;
  const alertId = Number(rawAlertId);
  if (!Number.isSafeInteger(alertId) || alertId <= 0) {
    return NextResponse.json({ error: "invalid_alert_id" }, { status: 400 });
  }

  const parsedBody = await parseSubscriptionAbuseActionBody(request);
  if (!parsedBody.ok) {
    return NextResponse.json({ error: parsedBody.error }, { status: parsedBody.status });
  }

  try {
    return NextResponse.json(
      await actOnAdminSubscriptionAbuse(auth.token, alertId, parsedBody.body)
    );
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    if (error instanceof BackendError) {
      const detail = typeof error.detail === "string" ? error.detail : undefined;
      return apiErrorResponse(
        error,
        {
          error: "subscription_abuse_action_failed",
          ...(detail ? { detail } : {}),
          ...(error.errorNumber ? { error_number: error.errorNumber } : {}),
        },
        { status: error.status }
      );
    }
    return apiErrorResponse(error, { error: "subscription_abuse_action_failed" }, { status: 502 });
  }
}
