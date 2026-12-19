import { backendFetch, BackendError } from "./client";

export interface ReferralSummary {
  referral_code: string;
  referral_code_kind: "auto" | "custom";
  referrals_count: number;
  cashback_total: string;
  referrals_active_count: number;
  cashback_percent: string;
  earnings_today: string;
  earnings_month: string;
  earnings_all_time: string;
  min_topup_for_bonus: string;
  referrer_bonus_amount: string;
  referred_bonus_amount: string;
}

// GET /me/referral (CabinetAuth) — always read the current code: a code change
// or a campaign-conflict rollback must be reflected from the backend, never a
// cached earlier value.
export async function fetchReferralSummary(token: string): Promise<ReferralSummary> {
  const res = await backendFetch("/me/referral", { method: "GET", token, cache: "no-store" });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch referral summary");
  }
  return res.json();
}

export interface BindReferralResponse {
  success: boolean;
  reason: "ok" | "empty" | "already_bound" | "topup_locked" | "not_found" | "self_referral";
}

// POST /me/referral/bind (CabinetAuth)
export async function bindReferral(token: string, code: string): Promise<BindReferralResponse> {
  const res = await backendFetch("/me/referral/bind", {
    method: "POST",
    token,
    body: JSON.stringify({ code }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to bind referral code");
  }
  return res.json();
}

export interface ChangeReferralCodeResponse {
  success: boolean;
  reason: "ok" | "taken" | "invalid_format";
  referral_code?: string;
}

// PATCH /me/referral/code (CabinetAuth)
export async function changeReferralCode(token: string, code: string): Promise<ChangeReferralCodeResponse> {
  const res = await backendFetch("/me/referral/code", {
    method: "PATCH",
    token,
    body: JSON.stringify({ code }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to change referral code");
  }
  return res.json();
}

export type ReferralInvitedStatus = "registered" | "active";

export interface ReferralInvitedItem {
  name: string;
  registered_at: string;
  status: ReferralInvitedStatus;
}

export interface ReferralInvitedResponse {
  items: ReferralInvitedItem[];
  total: number;
  page: number;
  page_size: number;
}

// GET /me/referral/invited (CabinetAuth)
export async function fetchReferralInvited(
  token: string,
  page: number,
  pageSize: number
): Promise<ReferralInvitedResponse> {
  const res = await backendFetch(`/me/referral/invited?page=${page}&page_size=${pageSize}`, {
    method: "GET",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch invited referrals");
  }
  return res.json();
}

export interface ReferralOperationItem {
  referred_user_name: string;
  amount: string;
  is_bonus: boolean;
  created_at: string;
}

export interface ReferralOperationsResponse {
  items: ReferralOperationItem[];
  total: number;
  page: number;
  page_size: number;
}

// GET /me/referral/operations (CabinetAuth)
export async function fetchReferralOperations(
  token: string,
  page: number,
  pageSize: number
): Promise<ReferralOperationsResponse> {
  const res = await backendFetch(`/me/referral/operations?page=${page}&page_size=${pageSize}`, {
    method: "GET",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch referral operations");
  }
  return res.json();
}
