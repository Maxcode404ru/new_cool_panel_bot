import type { SubscriptionAbuseAction } from "./subscription-abuse-query.ts";

export interface ValidatedSubscriptionAbuseActionBody {
  action: SubscriptionAbuseAction;
  duration_days?: number;
}

export type SubscriptionAbuseActionBodyResult =
  | { ok: true; body: ValidatedSubscriptionAbuseActionBody }
  | { ok: false; status: 400 | 422; error: "invalid_body" | "invalid_abuse_action" | "invalid_ban_duration" };

const ACTIONS: readonly SubscriptionAbuseAction[] = ["ban", "ban_period", "reissue", "dismiss"];

/** Parses and validates a subscription-abuse action request without side effects. */
export async function parseSubscriptionAbuseActionBody(
  request: Pick<Request, "json">,
): Promise<SubscriptionAbuseActionBodyResult> {
  let value: unknown;
  try {
    value = await request.json();
  } catch {
    return { ok: false, status: 400, error: "invalid_body" };
  }

  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, status: 400, error: "invalid_body" };
  }

  const body = value as { action?: unknown; duration_days?: unknown };
  if (!ACTIONS.includes(body.action as SubscriptionAbuseAction)) {
    return { ok: false, status: 422, error: "invalid_abuse_action" };
  }

  const action = body.action as SubscriptionAbuseAction;
  const durationDays = body.duration_days;
  if (
    action === "ban_period" &&
    (!Number.isInteger(durationDays) || Number(durationDays) < 1 || Number(durationDays) > 3650)
  ) {
    return { ok: false, status: 422, error: "invalid_ban_duration" };
  }
  if (action !== "ban_period" && durationDays !== undefined) {
    return { ok: false, status: 422, error: "invalid_body" };
  }

  return {
    ok: true,
    body: {
      action,
      ...(action === "ban_period" ? { duration_days: Number(durationDays) } : {}),
    },
  };
}
