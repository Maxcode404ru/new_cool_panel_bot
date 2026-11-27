import { backendFetch, BackendError } from "./client";

export interface AdminStatisticsOverview {
  online_now: number;
  active_subscriptions: number;
  ever_subscribed: number;
  nodes_online: number;
  nodes_total: number;
}

// GET /admin/stats/statistics/overview (AdminAuth)
export async function fetchAdminStatisticsOverview(token: string): Promise<AdminStatisticsOverview> {
  const res = await backendFetch("/admin/stats/statistics/overview", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch statistics overview");
  }
  return res.json();
}

export interface AdminNode {
  uuid: string;
  name: string;
  address: string;
  country_code: string;
  is_connected: boolean;
  is_disabled: boolean;
  xray_version: string | null;
  uptime_seconds: number | null;
  users_online: number;
  traffic_used_bytes: number | null;
}

// GET /admin/nodes (AdminAuth)
export async function fetchAdminNodes(token: string): Promise<AdminNode[]> {
  const res = await backendFetch("/admin/nodes", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin nodes");
  }
  return res.json();
}

// POST /admin/nodes/{uuid}/toggle (AdminAuth)
export async function toggleAdminNode(token: string, uuid: string, disabled: boolean): Promise<AdminNode> {
  const res = await backendFetch(`/admin/nodes/${uuid}/toggle`, {
    method: "POST",
    token,
    body: JSON.stringify({ disabled }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to toggle node");
  }
  return res.json();
}

// POST /admin/nodes/{uuid}/restart (AdminAuth)
export async function restartAdminNode(token: string, uuid: string): Promise<void> {
  const res = await backendFetch(`/admin/nodes/${uuid}/restart`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to restart node");
  }
}

export interface AdminWeeklyRevenue {
  week_start: string;
  monday: string;
  tuesday: string;
  wednesday: string;
  thursday: string;
  friday: string;
  saturday: string;
  sunday: string;
}

// GET /admin/stats/revenue/weekly (AdminAuth)
export async function fetchAdminWeeklyRevenue(token: string): Promise<AdminWeeklyRevenue> {
  const res = await backendFetch("/admin/stats/revenue/weekly", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch weekly revenue");
  }
  return res.json();
}

export interface AdminSubscriptionStats {
  active: number;
  expired: number;
  new_today: number;
  new_week: number;
  new_month: number;
}

// GET /admin/stats/statistics/subscriptions (AdminAuth)
export async function fetchAdminSubscriptionStats(token: string): Promise<AdminSubscriptionStats> {
  const res = await backendFetch("/admin/stats/statistics/subscriptions", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch subscription stats");
  }
  return res.json();
}

export interface AdminPlanStat {
  plan_id: number;
  name_ru: string;
  name_en: string;
  is_trial: boolean;
  active_count: number;
  new_today: number;
  new_week: number;
  new_month: number;
}

// GET /admin/stats/statistics/plans (AdminAuth)
export async function fetchAdminPlanStats(token: string): Promise<AdminPlanStat[]> {
  const res = await backendFetch("/admin/stats/statistics/plans", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch plan stats");
  }
  return res.json();
}

export type TopReferralsSort = "count" | "revenue";

export interface AdminTopReferralItem {
  user_id: number;
  telegram_id: number;
  username: string | null;
  invited_count: number;
  earnings_total: string;
}

// GET /admin/stats/statistics/top-referrals (AdminAuth)
export async function fetchAdminTopReferrals(
  token: string,
  sort: TopReferralsSort
): Promise<AdminTopReferralItem[]> {
  const res = await backendFetch(`/admin/stats/statistics/top-referrals?sort=${sort}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch top referrals");
  }
  return res.json();
}

export interface AdminTopAdCampaignItem {
  id: number;
  name: string;
  revenue: string;
  registrations: number;
  conversion_percent: string;
}

export interface AdminAdCampaignsStats {
  items: AdminTopAdCampaignItem[];
  all_time_revenue: string;
}

// GET /admin/stats/statistics/ad-campaigns (AdminAuth)
export async function fetchAdminAdCampaignsStats(token: string): Promise<AdminAdCampaignsStats> {
  const res = await backendFetch("/admin/stats/statistics/ad-campaigns", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch ad campaign stats");
  }
  return res.json();
}
