import "server-only";
import type { AdminPromoCodeInput, PromoType } from "@/lib/api";

const PROMO_TYPES: PromoType[] = ["balance_topup", "subscription_days", "full_plan", "discount"];
// English letters/digits only, 3-32 chars — the code itself doubles as what
// the user types to redeem it, so it's normalized to uppercase server-side.
const CODE_PATTERN = /^[A-Z0-9]{3,32}$/;

export function isValidAdminPromoCodeInput(body: unknown, partial: boolean): body is Partial<AdminPromoCodeInput> {
  if (typeof body !== "object" || body === null) return false;
  const b = body as Record<string, unknown>;

  const has = (key: string) => Object.prototype.hasOwnProperty.call(b, key);
  const required = (key: string, ok: boolean) => (partial ? !has(key) || ok : has(key) && ok);
  const optional = (key: string, ok: boolean) => !has(key) || ok;

  return (
    required("code", typeof b.code === "string" && CODE_PATTERN.test((b.code as string).toUpperCase())) &&
    required("promo_type", PROMO_TYPES.includes(b.promo_type as PromoType)) &&
    optional("balance_amount", b.balance_amount === null || typeof b.balance_amount === "string") &&
    optional("subscription_days", b.subscription_days === null || typeof b.subscription_days === "number") &&
    optional("plan_id", b.plan_id === null || typeof b.plan_id === "number") &&
    optional("plan_duration_days", b.plan_duration_days === null || typeof b.plan_duration_days === "number") &&
    optional("discount_percent", b.discount_percent === null || typeof b.discount_percent === "number") &&
    optional("discount_plan_id", b.discount_plan_id === null || typeof b.discount_plan_id === "number") &&
    optional(
      "discount_duration_hours",
      b.discount_duration_hours === null || typeof b.discount_duration_hours === "number"
    ) &&
    required("max_uses", typeof b.max_uses === "number") &&
    required("expires_at", typeof b.expires_at === "string") &&
    required("is_active", typeof b.is_active === "boolean")
  );
}
