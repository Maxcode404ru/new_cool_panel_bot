import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { Locale } from "@/lib/i18n";

const CABINET_DEPENDENCY_TIMEOUT_MS = 10_000;

export interface CabinetSquad {
  id: string;
  name: string;
}

export interface CabinetSubscription {
  subscription_status: "active" | "inactive" | "expired";
  // Optional during the backend contract rollout; the name/duration fallback
  // keeps the renewal picker compatible with older backend containers.
  current_plan_id?: number | null;
  current_plan_period_id?: number | null;
  current_plan_name: string | null;
  current_plan_display_name?: string | null;
  current_plan_icon_revision?: number | null;
  subscription_expires_at: string | null;
  subscription_frozen_at?: string | null;
  subscription_frozen_seconds?: number | null;
  /** Additive backend contract: own paid time is active before a held gift. */
  gift_hold_status?: "personal_period" | "gift_paused" | null;
  traffic_limit_bytes: number | null;
  traffic_used_bytes: number;
  // Additive backend contract: null when the plan has no reset mode.
  traffic_reset_mode?: "global_monthly" | "billing_cycle_monthly" | null;
  traffic_reset_at?: string | null;
  device_limit: number;
  // Plan's hard cap on total slots (base + add-ons), null = uncapped.
  device_limit_max: number | null;
  // Currently-active add-on slots (0 if none purchased or the period expired).
  device_addon_count: number;
  // A scheduled-but-not-yet-applied decrease target (POST /me/device-addon/decrease),
  // null when none is pending — see DeviceManagementPanel's decrease control.
  device_addon_pending_count: number | null;
  devices_connected: number;
  subscription_url: string | null;
  squads: CabinetSquad[];
  // Total next-renewal price, including the auto-renewing device add-on.
  renewal_price?: string | null;
  renewal_duration_days?: number | null;
  // Breakdown of renewal_price — plan-only vs. the sticky addon's own
  // auto-renewal cost. Both null exactly when renewal_price is null.
  renewal_plan_price?: string | null;
  renewal_device_addon_price?: string | null;
}

// GET /me/subscription (CabinetAuth)
export async function fetchSubscription(token: string, lang: Locale): Promise<CabinetSubscription> {
  const res = await backendFetch(`/me/subscription?lang=${lang}`, {
    method: "GET",
    token,
    timeoutMs: CABINET_DEPENDENCY_TIMEOUT_MS,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch subscription", await readErrorDetail(res));
  }
  return res.json();
}

export interface CabinetDevice {
  hwid: string;
  alias: string | null;
  connected_at: string;
  // Pending backend contract — see BACKEND_SYNC.md. Optional until the API
  // starts returning them; render code must fall back gracefully.
  model?: string | null;
  updated_at?: string | null;
}

// GET /me/devices (CabinetAuth)
export async function fetchDevices(token: string): Promise<CabinetDevice[]> {
  const res = await backendFetch("/me/devices", {
    method: "GET",
    token,
    timeoutMs: CABINET_DEPENDENCY_TIMEOUT_MS,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch devices", await readErrorDetail(res));
  }
  return res.json();
}

// PATCH /me/devices/{hwid} (CabinetAuth)
export async function renameDevice(token: string, hwid: string, alias: string): Promise<CabinetDevice> {
  const res = await backendFetch(`/me/devices/${encodeURIComponent(hwid)}`, {
    method: "PATCH",
    token,
    body: JSON.stringify({ alias }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to rename device");
  }
  return res.json();
}

// DELETE /me/devices/{hwid} (CabinetAuth)
export interface DeleteDeviceResult {
  already_absent: boolean;
}

export async function deleteDevice(token: string, hwid: string): Promise<DeleteDeviceResult> {
  const res = await backendFetch(`/me/devices/${encodeURIComponent(hwid)}`, {
    method: "DELETE",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to delete device");
  }
  return { already_absent: res.headers.get("x-device-status") === "already_absent" };
}

// POST /me/subscription/regenerate-link (CabinetAuth)
export async function regenerateSubscriptionLink(token: string): Promise<{ subscription_url: string }> {
  const res = await backendFetch("/me/subscription/regenerate-link", { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to regenerate subscription link");
  }
  return res.json();
}

export interface DeviceAddonPurchaseResponse {
  status: "ok";
  price: string;
  devices_total: number;
  balance: string;
}

export async function purchaseDeviceAddon(token: string, quantity: number): Promise<DeviceAddonPurchaseResponse> {
  const res = await backendFetch("/me/device-addon/purchase", {
    method: "POST",
    token,
    body: JSON.stringify({ quantity }),
  });
  if (!res.ok) {
    let detail: unknown;
    try {
      const body: unknown = await res.json();
      if (body && typeof body === "object" && "detail" in body) detail = body.detail;
    } catch {
      // no JSON body
    }
    throw new BackendError(res.status, "Failed to purchase device addon", detail);
  }
  return res.json();
}

export interface SubscriptionQuote {
  mode: "fresh" | "renewal" | "switch" | "gift";
  plan_price: string;
  discount_percent?: number | null;
  discount_amount?: string;
  explicit_addon_price: string;
  auto_renew_addon_price: string;
  switch_addon_surcharge: string;
  total: string;
  resulting_device_addon_count: number;
  converted_days?: number;
  promo_code: string | null;
}

export async function quoteSubscriptionPurchase(
  token: string,
  input: { plan_id: number; period_id: number; device_addon_quantity?: number; is_gift?: boolean }
): Promise<SubscriptionQuote> {
  const res = await backendFetch("/me/subscription/quote", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to quote subscription purchase", detail);
  }
  return res.json();
}

export interface DeviceAddonQuote {
  price: string;
  error_code: string | null;
}

// POST /me/device-addon/quote (CabinetAuth) — pure price preview for the
// self-service increase, always 200 (no charge, error surfaced as error_code).
export async function quoteDeviceAddon(token: string, quantity: number): Promise<DeviceAddonQuote> {
  const res = await backendFetch("/me/device-addon/quote", {
    method: "POST",
    token,
    body: JSON.stringify({ quantity }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to quote device addon");
  }
  return res.json();
}

export interface DeviceAddonDecreaseResult {
  status: "ok";
  current_count: number;
  pending_target: number | null;
  effective_from: "next_renewal";
}

export async function decreaseDeviceAddon(token: string, targetCount: number): Promise<DeviceAddonDecreaseResult> {
  const res = await backendFetch("/me/device-addon/decrease", {
    method: "POST",
    token,
    body: JSON.stringify({ target_count: targetCount }),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to schedule device addon decrease", detail);
  }
  return res.json();
}
