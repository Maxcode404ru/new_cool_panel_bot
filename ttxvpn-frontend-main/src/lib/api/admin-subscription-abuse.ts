import { backendFetch, readErrorDetail, BackendError } from "./client";
import type {
  SubscriptionAbuseAction,
  SubscriptionAbuseStatus,
} from "../subscription-abuse-query.ts";

export type { SubscriptionAbuseAction, SubscriptionAbuseStatus } from "../subscription-abuse-query.ts";
export { SUBSCRIPTION_ABUSE_STATUSES } from "../subscription-abuse-query.ts";

export interface SubscriptionAbuseAlert {
  id: number;
  user_id: number;
  telegram_id: number | null;
  username: string | null;
  display_name: string;
  current_plan_name: string | null;
  ip_count: number;
  device_limit: number;
  status: SubscriptionAbuseStatus;
  detected_at: string;
  notified_at: string | null;
  action: string | null;
  resolved_at: string | null;
}

export interface SubscriptionAbuseAlertList {
  items: SubscriptionAbuseAlert[];
  total: number;
  page: number;
  page_size: number;
}

export interface SubscriptionAbuseActionInput {
  action: SubscriptionAbuseAction;
  duration_days?: number;
}

// GET /admin/subscription-abuse (AdminAuth)
export async function fetchAdminSubscriptionAbuse(
  token: string,
  params: { status?: string; page?: number; pageSize?: number } = {}
): Promise<SubscriptionAbuseAlertList> {
  const search = new URLSearchParams();
  if (params.status) search.set("status_filter", params.status);
  search.set("page", String(params.page ?? 1));
  search.set("page_size", String(params.pageSize ?? 20));
  const res = await backendFetch(`/admin/subscription-abuse?${search.toString()}`, {
    method: "GET",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch subscription abuse alerts", await readErrorDetail(res));
  }
  return res.json();
}

// POST /admin/subscription-abuse/{alert_id}/action (AdminAuth)
export async function actOnAdminSubscriptionAbuse(
  token: string,
  alertId: number,
  input: SubscriptionAbuseActionInput
): Promise<SubscriptionAbuseAlert> {
  const res = await backendFetch(`/admin/subscription-abuse/${alertId}/action`, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to apply subscription abuse action", await readErrorDetail(res));
  }
  return res.json();
}
