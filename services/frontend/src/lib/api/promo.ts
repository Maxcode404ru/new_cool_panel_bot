import { backendFetch, readErrorDetail, BackendError } from "./client";

export type PromoType = "balance_topup" | "subscription_days" | "full_plan" | "discount";

export interface AdminPromoCode {
  id: number;
  code: string;
  promo_type: PromoType;
  balance_amount: string | null;
  subscription_days: number | null;
  plan_id: number | null;
  plan_duration_days: number | null;
  discount_percent: number | null;
  // null = discount applies to every plan, only meaningful when promo_type === "discount"
  discount_plan_id: number | null;
  discount_duration_hours: number | null;
  max_uses: number;
  uses_count: number;
  expires_at: string;
  is_active: boolean;
  created_at: string;
}

export type AdminPromoCodeInput = Omit<AdminPromoCode, "id" | "uses_count" | "created_at">;

// GET /admin/promo-codes (AdminAuth)
export async function fetchAdminPromoCodes(token: string): Promise<AdminPromoCode[]> {
  const res = await backendFetch("/admin/promo-codes", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin promo codes");
  }
  return res.json();
}

// GET /admin/promo-codes/{id} (AdminAuth)
export async function fetchAdminPromoCode(token: string, id: number): Promise<AdminPromoCode> {
  const res = await backendFetch(`/admin/promo-codes/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin promo code");
  }
  return res.json();
}

// POST /admin/promo-codes (AdminAuth)
export async function createAdminPromoCode(token: string, input: AdminPromoCodeInput): Promise<AdminPromoCode> {
  const res = await backendFetch("/admin/promo-codes", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create admin promo code", detail);
  }
  return res.json();
}

// PATCH /admin/promo-codes/{id} (AdminAuth)
export async function updateAdminPromoCode(
  token: string,
  id: number,
  input: Partial<AdminPromoCodeInput>
): Promise<AdminPromoCode> {
  const res = await backendFetch(`/admin/promo-codes/${id}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to update admin promo code", detail);
  }
  return res.json();
}

// DELETE /admin/promo-codes/{id} (AdminAuth)
export async function deleteAdminPromoCode(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/promo-codes/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to delete admin promo code");
  }
}

export interface GiftPromoInfo {
  code: string;
  plan_id: number;
  plan_name: string;
  plan_name_ru: string | null;
  plan_name_en: string | null;
  plan_icon_revision: number | null;
  /** Null when the originally purchased catalog period was removed. */
  period_id: number | null;
  duration_days: number;
  device_addon_quantity: number;
}

export type GiftChangeMode = "fresh" | "renewal" | "switch" | "already_activated";

export interface GiftPromoChange {
  mode: GiftChangeMode;
  current_plan_name: string | null;
  current_plan_expires_at: string | null;
  new_plan_name: string;
  /** Null for the idempotent `already_activated` result when no expiry is stored. */
  new_expires_at: string | null;
  converted_days: number;
  duration_days: number;
  device_addon_quantity: number;
  resulting_device_addon_count: number;
}

export type PromoApplyResult =
  | { status: "success"; promo_type: "balance_topup"; amount: string }
  | { status: "success"; promo_type: "subscription_days"; days: number; new_expires_at: string }
  | {
      status: "success";
      promo_type: "full_plan";
      plan_name_ru: string;
      plan_name_en: string;
      days: number;
      new_expires_at: string;
    }
  | {
      status: "success";
      promo_type: "discount";
      discount_percent: number;
      // null = discount applies to every plan
      plan_name_ru: string | null;
      plan_name_en: string | null;
      // null = discount never expires; otherwise the ISO deadline by which the
      // user must complete a purchase for the discount to still apply
      discount_expires_at: string | null;
    }
  | {
      status: "success";
      promo_type: "gift";
      gift: GiftPromoInfo;
      change: GiftPromoChange;
    }
  | {
      status: "confirmation_required";
      promo_type: "gift";
      gift: GiftPromoInfo;
      change: GiftPromoChange;
    }
  | { status: "invalid"; reason: "not_found" | "expired" | "disabled" | "exhausted" }
  | {
      status: "ineligible";
      promo_type?: "gift";
      reason:
        | "already_used"
        | "requires_active_subscription"
        | "requires_no_active_subscription"
        | "activation_in_progress"
        | "revoked";
    };

// POST /me/promo/apply (CabinetAuth)
export async function applyPromoCode(token: string, code: string, confirm = false): Promise<PromoApplyResult> {
  const res = await backendFetch("/me/promo/apply", {
    method: "POST",
    token,
    body: JSON.stringify({ code, confirm }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to apply promo code", detail);
  }
  return res.json();
}
