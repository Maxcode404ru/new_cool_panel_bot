import { backendFetch, readErrorDetail, BackendError } from "./client";

export interface AdminUserDetail {
  id: number;
  telegram_id: number | null;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
  openid_display_name: string | null;
  openid_email: string | null;
  created_at: string;
  last_activity_at: string | null;
  is_banned: boolean;
  ban_reason: string | null;
  ban_until: string | null;
  bot_blocked: boolean;
  trial_used: boolean;
  balance: string;
  total_spent: string;
  subscription_status: "active" | "inactive" | "expired";
  current_plan_name: string | null;
  subscription_expires_at: string | null;
  subscription_frozen_at?: string | null;
  subscription_frozen_seconds?: number | null;
  traffic_limit_bytes: number | null;
  traffic_used_bytes: number;
  device_limit: number;
  devices_connected: number;
  subscription_url: string | null;
  privilege_id: number;
  campaign_id: number | null;
}

// GET /admin/users/{id} (AdminAuth)
export async function fetchAdminUserDetail(token: string, id: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin user detail");
  }
  return res.json();
}

export async function setAdminUserBanned(
  token: string,
  id: number,
  banned: boolean,
  opts: { reason?: string; until?: string } = {}
): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/ban`, {
    method: "POST",
    token,
    body: JSON.stringify({ banned, reason: opts.reason || null, until: opts.until || null }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to update ban status", detail);
  }
  return res.json();
}

// DELETE /admin/users/{id} (AdminAuth)
export async function deleteAdminUser(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/users/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to delete user");
  }
}

// POST /admin/users/{id}/trial/reset (AdminAuth)
export async function resetAdminUserTrial(token: string, id: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/trial/reset`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to reset trial");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/regenerate-link (AdminAuth)
export async function regenerateAdminUserLink(token: string, id: number): Promise<{ subscription_url: string }> {
  const res = await backendFetch(`/admin/users/${id}/subscription/regenerate-link`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to regenerate subscription link");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/change-plan (AdminAuth)
export async function changeAdminUserPlan(token: string, id: number, planId: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/change-plan`, {
    method: "POST",
    token,
    body: JSON.stringify({ plan_id: planId }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to change plan");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/add-days (AdminAuth)
export async function addAdminUserDays(token: string, id: number, days: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/add-days`, {
    method: "POST",
    token,
    body: JSON.stringify({ days }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to add days");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/deduct-days (AdminAuth)
export async function deductAdminUserDays(token: string, id: number, days: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/deduct-days`, {
    method: "POST",
    token,
    body: JSON.stringify({ days }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to deduct days");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/disable (AdminAuth)
export async function disableAdminUserSubscription(token: string, id: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/disable`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to disable subscription");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/activate-account (AdminAuth)
export async function activateAdminUserAccount(token: string, id: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/activate-account`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to activate account");
  }
  return res.json();
}

// POST /admin/users/{id}/subscription/create (AdminAuth)
export async function createAdminUserSubscription(
  token: string,
  id: number,
  planId: number,
  periodId: number
): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/create`, {
    method: "POST",
    token,
    body: JSON.stringify({ plan_id: planId, period_id: periodId }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to create subscription");
  }
  return res.json();
}

export type AdminLimitMode = "add" | "deduct" | "set";

// PATCH /admin/users/{id}/subscription/traffic-limit (AdminAuth)
export async function updateAdminUserTrafficLimit(
  token: string,
  id: number,
  body: { mode: AdminLimitMode; value_bytes: number; permanent: boolean }
): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/traffic-limit`, {
    method: "PATCH",
    token,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update traffic limit");
  }
  return res.json();
}

// PATCH /admin/users/{id}/subscription/device-limit (AdminAuth)
export async function updateAdminUserDeviceLimit(
  token: string,
  id: number,
  body: { mode: AdminLimitMode; value: number; permanent: boolean }
): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/subscription/device-limit`, {
    method: "PATCH",
    token,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update device limit");
  }
  return res.json();
}

export interface AdminUserConnectionInfo {
  first_connected_at: string | null;
  last_connected_at: string | null;
}

export interface AdminUserReferralOverrides {
  cashback_percent: number | null;
  bonus_min_topup: number | null;
  referrer_bonus: number | null;
  referred_bonus: number | null;
}

export interface AdminUserReferralSettings {
  user_id: number;
  overrides: AdminUserReferralOverrides;
  effective: {
    cashback_percent: number;
    bonus_min_topup: number;
    referrer_bonus: number;
    referred_bonus: number;
  };
  updated_at: string | null;
}

export type AdminUserReferralSettingsUpdate = Partial<AdminUserReferralOverrides>;

// GET /admin/users/{id}/referral-settings (AdminAuth)
export async function fetchAdminUserReferralSettings(token: string, id: number): Promise<AdminUserReferralSettings> {
  const res = await backendFetch(`/admin/users/${id}/referral-settings`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch user referral settings", await readErrorDetail(res));
  }
  return res.json();
}

// PATCH /admin/users/{id}/referral-settings (AdminAuth)
export async function updateAdminUserReferralSettings(
  token: string,
  id: number,
  input: AdminUserReferralSettingsUpdate,
): Promise<AdminUserReferralSettings> {
  const res = await backendFetch(`/admin/users/${id}/referral-settings`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update user referral settings", await readErrorDetail(res));
  }
  return res.json();
}

// POST /admin/users/{id}/privilege (AdminAuth)
export async function setAdminUserPrivilege(token: string, id: number, privilegeId: number): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/privilege`, {
    method: "POST",
    token,
    body: JSON.stringify({ privilege_id: privilegeId }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to set user privilege");
  }
  return res.json();
}

// POST /admin/users/{id}/campaign (AdminAuth) — campaignId null clears it
export async function setAdminUserCampaign(token: string, id: number, campaignId: number | null): Promise<AdminUserDetail> {
  const res = await backendFetch(`/admin/users/${id}/campaign`, {
    method: "POST",
    token,
    body: JSON.stringify({ campaign_id: campaignId }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to set user campaign");
  }
  return res.json();
}

// GET /admin/users/{id}/connection (AdminAuth)
export async function fetchAdminUserConnectionInfo(token: string, id: number): Promise<AdminUserConnectionInfo> {
  const res = await backendFetch(`/admin/users/${id}/connection`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch connection info");
  }
  return res.json();
}

export interface AdminUserDevice {
  hwid: string;
  alias: string | null;
  original_name: string | null;
  added_at: string;
  last_request_at: string;
}

// GET /admin/users/{id}/devices (AdminAuth)
export async function fetchAdminUserDevices(token: string, id: number): Promise<AdminUserDevice[]> {
  const res = await backendFetch(`/admin/users/${id}/devices`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch user devices");
  }
  return res.json();
}

// POST /admin/users/{id}/devices/reset (AdminAuth)
export async function resetAdminUserDevices(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/users/${id}/devices/reset`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to reset devices");
  }
}

export interface AdminUserSubscriptionRequest {
  requested_at: string;
  ip: string | null;
  user_agent: string | null;
}

export interface AdminUserSubscriptionRequestsResponse {
  items: AdminUserSubscriptionRequest[];
  total: number;
  page: number;
  page_size: number;
}

// GET /admin/users/{id}/subscription/requests (AdminAuth) — capped at 24 records (Remnawave's own limit)
export async function fetchAdminUserSubscriptionRequests(
  token: string,
  id: number,
  page: number
): Promise<AdminUserSubscriptionRequestsResponse> {
  const res = await backendFetch(`/admin/users/${id}/subscription/requests?page=${page}&page_size=10`, {
    method: "GET",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch subscription requests");
  }
  return res.json();
}
