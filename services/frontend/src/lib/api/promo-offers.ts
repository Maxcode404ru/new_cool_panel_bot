import { backendFetch, BackendError, readErrorDetailUnknown } from "./client";

export { TELEGRAM_COMMUNITY_PROMO_CODE } from "../promo-offer";

export interface TelegramCommunityOfferBenefits {
  discount_enabled: boolean;
  free_subscription: {
    plan_id: number;
    duration_days: number;
  } | null;
}

export interface AdminTelegramCommunityOffer {
  enabled: boolean;
  chat_id: string | null;
  community_name: string | null;
  resolved_community_name: string | null;
  display_community_name: string | null;
  join_url: string | null;
  resolved_join_url: string | null;
  effective_join_url: string | null;
  discount_percent: number;
  plan_ids: number[];
  benefits?: TelegramCommunityOfferBenefits;
  bot_admin_verified_at: string | null;
  ready: boolean;
}

export interface AdminTelegramCommunityOfferInput {
  enabled: boolean;
  chat_id: string | null;
  community_name: string | null;
  join_url: string | null;
  discount_percent: number;
  plan_ids: number[];
  benefits?: TelegramCommunityOfferBenefits;
}

export interface CabinetTelegramCommunityOfferStatus {
  enabled: boolean;
  community_name: string | null;
  join_url: string | null;
  discount_percent: number | null;
  plan_ids: number[];
  benefits?: TelegramCommunityOfferBenefits;
  free_subscription_claim_status?: "available" | "claimed" | "not_eligible" | null;
  is_member: boolean | null;
  verified_at: string | null;
}

export async function fetchTelegramCommunityOfferStatus(token: string): Promise<CabinetTelegramCommunityOfferStatus> {
  const res = await backendFetch("/me/promo/telegram-community", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch Telegram community offer status", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function fetchAdminTelegramCommunityOffer(token: string): Promise<AdminTelegramCommunityOffer> {
  const res = await backendFetch("/admin/promo-offers/telegram-community", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch Telegram community offer", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function updateAdminTelegramCommunityOffer(
  token: string,
  input: AdminTelegramCommunityOfferInput
): Promise<AdminTelegramCommunityOffer> {
  const res = await backendFetch("/admin/promo-offers/telegram-community", {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update Telegram community offer", await readErrorDetailUnknown(res));
  }
  return res.json();
}
