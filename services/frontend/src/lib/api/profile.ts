import { cache } from "react";
import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { Locale } from "@/lib/i18n";

export interface CabinetProfile {
  // Nullable since 31.08.2026 — a user created via Google/Yandex/Discord (or
  // migrated from Bedolaga without a Telegram identity) has no telegram_id.
  telegram_id: number | null;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
  registered_at: string;
  subscription_status: "active" | "inactive" | "expired";
  subscription_expires_at: string | null;
  traffic_limit_bytes: number | null;
  traffic_used_bytes: number;
  // Additive backend contract: null when the plan has no reset mode.
  traffic_reset_mode?: "global_monthly" | "billing_cycle_monthly" | null;
  traffic_reset_at?: string | null;
  balance: string;
  current_plan_name: string | null;
  current_plan_display_name?: string | null;
  subscription_frozen_at?: string | null;
  subscription_frozen_seconds?: number | null;
  /** Additive backend contract: own paid time is active before a held gift. */
  gift_hold_status?: "personal_period" | "gift_paused" | null;
  privilege_id: number;
  privilege_name: string;
  notifications_muted: boolean;
  // Backend-selected verified email, null when no verified email exists.
  email: string | null;
  // Self-service autosubscription-renewal toggle, default true. See
  // PATCH /me/settings below.
  autopay_enabled: boolean;
  // Additive avatar contract: Telegram profile photo (a https://t.me/i/userpic
  // URL) requested from the backend in BACKEND_SYNC.md. Absent/null with the
  // current backend — the UI falls back to the name initial.
  photo_url?: string | null;
}

// GET /me (CabinetAuth) — cached per-request (React.cache) since layout and
// page both call this with the same token on the same request.
export const fetchMe = cache(async (token: string, lang: Locale): Promise<CabinetProfile> => {
  const res = await backendFetch(`/me?lang=${lang}`, { method: "GET", token });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to fetch current user profile", detail);
  }
  return res.json();
});

// PATCH /me/settings (CabinetAuth)
export async function updateNotificationsMuted(
  token: string,
  muted: boolean
): Promise<{ notifications_muted: boolean }> {
  const res = await backendFetch("/me/settings", {
    method: "PATCH",
    token,
    body: JSON.stringify({ notifications_muted: muted }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update notification settings");
  }
  return res.json();
}

export async function updateAutopayEnabled(
  token: string,
  enabled: boolean
): Promise<{ autopay_enabled: boolean }> {
  const res = await backendFetch("/me/settings", {
    method: "PATCH",
    token,
    body: JSON.stringify({ autopay_enabled: enabled }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update autopay settings");
  }
  return res.json();
}
