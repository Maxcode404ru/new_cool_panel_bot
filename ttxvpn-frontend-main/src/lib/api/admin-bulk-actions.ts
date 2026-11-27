import { backendFetch, BackendError } from "./client";

export type BulkActionStatus = "active" | "expired" | "no_subscription" | "trial";

export interface BulkActionFilter {
  plan_ids: number[];
  privilege_ids: number[];
  campaign_ids: number[];
  statuses: BulkActionStatus[];
}

export type BulkActionType =
  | "add_days"
  | "remove_days"
  | "change_plan"
  | "remove_plan"
  | "grant_discount"
  | "set_privilege"
  | "ban";

export interface BulkActionSpec {
  type: BulkActionType;
  params: Record<string, unknown>;
}

export interface BulkActionJob {
  id: number;
  status: "pending" | "running" | "completed" | "completed_with_errors" | "failed";
  matched_count: number;
  succeeded_count: number;
  failed_count: number;
  errors: { user_id: number; error: string }[];
  created_at: string;
  completed_at: string | null;
}

// POST /admin/bulk-actions/preview (AdminAuth)
export async function previewBulkAction(token: string, filter: BulkActionFilter): Promise<{ matched_count: number }> {
  const res = await backendFetch("/admin/bulk-actions/preview", {
    method: "POST",
    token,
    body: JSON.stringify(filter),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to preview bulk action");
  }
  return res.json();
}

// POST /admin/bulk-actions/apply (AdminAuth)
export async function applyBulkAction(
  token: string,
  filter: BulkActionFilter,
  action: BulkActionSpec
): Promise<BulkActionJob> {
  const res = await backendFetch("/admin/bulk-actions/apply", {
    method: "POST",
    token,
    body: JSON.stringify({ filter, action }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to apply bulk action");
  }
  return res.json();
}

// GET /admin/bulk-actions/{job_id} (AdminAuth) — poll until status is
// completed/completed_with_errors/failed.
export async function fetchBulkActionJob(token: string, jobId: number): Promise<BulkActionJob> {
  const res = await backendFetch(`/admin/bulk-actions/${jobId}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch bulk action job");
  }
  return res.json();
}
