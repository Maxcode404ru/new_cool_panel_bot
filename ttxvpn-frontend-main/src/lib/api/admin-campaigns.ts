import { backendFetch, BackendError, readErrorDetailUnknown } from "./client";

export type CampaignBonusType = "none" | "balance" | "plan" | "privilege" | "discount" | "cashback";

export type CampaignPlanDuration =
  | { mode: "days"; days: number }
  | { mode: "period"; period_id: number };

export type CampaignBonus =
  | { type: "none" }
  | { type: "balance"; amount_rub: string }
  | { type: "plan"; plan_id: number; duration: CampaignPlanDuration }
  | { type: "privilege"; privilege_id: number }
  | { type: "discount"; percent: number }
  | { type: "cashback"; mode: "percent" | "fixed"; value: string; min_topup_rub: string };

export interface AdminCampaign {
  id: number;
  name: string;
  label?: string;
  bonuses?: CampaignBonus[];
  created_at: string;
  user_count: number;
}

export interface AdminCampaignCapabilities {
  feature_version: number;
}

export interface AdminCampaignCreateInput {
  name: string;
  label: string;
  bonuses: CampaignBonus[];
}

export interface AdminCampaignUpdateInput {
  name?: string;
  bonuses?: CampaignBonus[];
}

export type AdminCampaignRange = "today" | "week" | "month" | "all" | "custom";

export interface AdminCampaignChartPoint {
  bucket_start_at: string;
  registration_count: number;
  balance_topups_rub: string;
}

export interface AdminCampaignStatistics {
  campaign: {
    id: number;
    name: string;
    label: string;
    bonus_types: string[];
  };
  registration_count: number;
  revenue_rub: string;
  plan_payers_count: number;
  conversion_percent: string;
  average_check_rub: string;
  external_payment_count: number;
  registration_methods: Array<{
    registration_method: string | null;
    registration_count: number;
  }>;
  top_payment_methods: Array<{
    payment_provider: string;
    payment_method: string | null;
    /** Canonical English label supplied by the backend; do not derive it from the locale. */
    payment_method_display: string | null;
    payment_count: number;
    revenue_rub: string;
  }>;
  chart: {
    range: AdminCampaignRange;
    time_zone: string;
    from_at: string;
    to_at: string;
    resolution: string;
    points: AdminCampaignChartPoint[];
  };
}

export interface AdminCampaignUser {
  user_id: number;
  display_name: string;
  registration_method: string | null;
  registered_at: string;
  total_topups_rub: string;
  status: "registered" | "balance_topped_up";
}

export interface AdminCampaignUsersPage {
  items: AdminCampaignUser[];
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
}

export interface AdminCampaignStatisticsQuery {
  range: AdminCampaignRange;
  timeZone: string;
  startDate?: string;
  endDate?: string;
}

async function throwResponseError(res: Response, message: string): Promise<never> {
  throw new BackendError(res.status, message, await readErrorDetailUnknown(res));
}

// GET /admin/campaigns (AdminAuth)
export async function fetchAdminCampaigns(token: string): Promise<AdminCampaign[]> {
  const res = await backendFetch("/admin/campaigns", { method: "GET", token });
  if (!res.ok) return throwResponseError(res, "Failed to fetch admin campaigns");
  return res.json();
}

// GET /admin/campaigns/capabilities (AdminAuth); absent on older backends.
export async function fetchAdminCampaignCapabilities(token: string): Promise<AdminCampaignCapabilities> {
  const res = await backendFetch("/admin/campaigns/capabilities", { method: "GET", token });
  if (!res.ok) return throwResponseError(res, "Failed to fetch campaign capabilities");
  return res.json();
}

// POST /admin/campaigns (AdminAuth)
export async function createAdminCampaign(token: string, input: AdminCampaignCreateInput): Promise<AdminCampaign> {
  const res = await backendFetch("/admin/campaigns", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) return throwResponseError(res, "Failed to create admin campaign");
  return res.json();
}

// PATCH /admin/campaigns/{id} (AdminAuth); campaign labels are immutable.
export async function updateAdminCampaign(
  token: string,
  id: number,
  input: AdminCampaignUpdateInput,
): Promise<AdminCampaign> {
  const res = await backendFetch(`/admin/campaigns/${id}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) return throwResponseError(res, "Failed to update admin campaign");
  return res.json();
}

// DELETE /admin/campaigns/{id} (AdminAuth)
export async function deleteAdminCampaign(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/campaigns/${id}`, { method: "DELETE", token });
  if (!res.ok) return throwResponseError(res, "Failed to delete admin campaign");
}

// GET /admin/campaigns/{id}/statistics (AdminAuth)
export async function fetchAdminCampaignStatistics(
  token: string,
  id: number,
  query: AdminCampaignStatisticsQuery,
): Promise<AdminCampaignStatistics> {
  const params = new URLSearchParams({ range: query.range, time_zone: query.timeZone });
  if (query.startDate) params.set("start_date", query.startDate);
  if (query.endDate) params.set("end_date", query.endDate);
  const res = await backendFetch(`/admin/campaigns/${id}/statistics?${params}`, { method: "GET", token });
  if (!res.ok) return throwResponseError(res, "Failed to fetch campaign statistics");
  return res.json();
}

// GET /admin/campaigns/{id}/users (AdminAuth)
export async function fetchAdminCampaignUsers(
  token: string,
  id: number,
  page: number,
  pageSize = 10,
): Promise<AdminCampaignUsersPage> {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  const res = await backendFetch(`/admin/campaigns/${id}/users?${params}`, { method: "GET", token });
  if (!res.ok) return throwResponseError(res, "Failed to fetch campaign users");
  return res.json();
}
