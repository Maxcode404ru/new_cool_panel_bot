import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const ru = JSON.parse(read("src/locales/ru.json")) as Record<string, unknown>;
const en = JSON.parse(read("src/locales/en.json")) as Record<string, unknown>;

function keyPaths(value: unknown, prefix = ""): string[] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [prefix];
  const out: string[] = [];
  for (const [key, child] of Object.entries(value as Record<string, unknown>)) {
    out.push(...keyPaths(child, prefix ? `${prefix}.${key}` : key));
  }
  return out;
}

function at(value: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((current, key) => {
    if (!current || typeof current !== "object") return undefined;
    return (current as Record<string, unknown>)[key];
  }, value);
}

test("RU and EN locale keys stay in sync for changed cabinet flows", () => {
  assert.deepEqual(keyPaths(ru).sort(), keyPaths(en).sort());
  for (const path of [
    "subscription.payment_minimum_error",
    "subscription.payment_account_changed_error",
    "subscription.renewal_plan_unavailable_notice",
    "subscription.renewal_catalog_unavailable_notice",
    "balance.payment_minimum_error",
    "balance.payment_account_changed_error",
    "balance.stars_refund_label",
    "balance.gift_refund_label",
    "promo_activate.account_changed_retry",
    "profile.merge_provisioning_in_progress",
    "profile.merge_account_changed_retry",
    "admin_plans.disabled_plan_hint",
    "admin_plans.field_is_active",
    "admin_plans.field_is_active_hint",
    "notifications.gift_refunded",
    "notifications.payment_refunded",
    "payment_status.refunded",
    "payment_status.refunded_hint",
    "payment_status.back_to_balance",
  ]) {
    assert.equal(typeof at(ru, path), "string", `ru ${path}`);
    assert.equal(typeof at(en, path), "string", `en ${path}`);
  }
});

test("campaign links use the plain Telegram label and gift holds disclose no buyer identity", () => {
  for (const path of [
    "src/components/cabinet/admin/campaigns/campaign-form-modal.tsx",
    "src/components/cabinet/admin/campaigns/campaign-statistics-panel.tsx",
  ]) {
    assert.doesNotMatch(read(path), /start=c_/, path);
  }
  for (const path of [
    "src/components/cabinet/subscription-summary-card.tsx",
    "src/components/cabinet/subscription/subscription-overview.tsx",
    "src/components/cabinet/subscription/subscription-paused.tsx",
  ]) {
    assert.match(read(path), /giftHoldStatus/, path);
  }
  for (const language of [ru, en]) {
    for (const path of [
      "dashboard.gift_hold_personal_period",
      "dashboard.gift_hold_gift_paused",
      "subscription.gift_hold_personal_period",
      "subscription.gift_hold_gift_paused",
      "promo_activate.gift_review_required",
    ]) {
      const message = String(at(language, path));
      assert.equal(message.includes("{"), false, path);
      assert.doesNotMatch(message, /@|telegram_id|username/i, path);
    }
  }
});

test("admin payment method forms have no configured minimum inputs or payloads", () => {
  for (const path of [
    "src/components/cabinet/admin/payment-methods/payment-methods-panel.tsx",
    "src/components/cabinet/admin/payment-methods/payment-method-card.tsx",
    "src/components/cabinet/admin/payment-methods/payment-method-option-row.tsx",
  ]) {
    const source = read(path);
    assert.doesNotMatch(source, /min_amount_rub|min_amount_label|option_min_amount_label/, path);
  }
  for (const path of [
    "src/components/cabinet/balance/topup-method-modal.tsx",
    "src/components/cabinet/subscription/plan-checkout-modal.tsx",
    "src/components/cabinet/payment-method-list.tsx",
    "src/components/cabinet/payment-method-grid.tsx",
  ]) {
    const source = read(path);
    assert.doesNotMatch(source, /min_amount_rub|min_amount_prefix|amount_below_minimum_prefix|shortfall_min_notice_prefix/, path);
  }
});

test("tariff deletion action is absent from the admin UI and frontend proxy", () => {
  const list = read("src/components/cabinet/admin/plans/plan-list.tsx");
  assert.doesNotMatch(list, /method:\s*"DELETE"|delete_button|delete_confirm/);
  assert.match(list, /disabled_plan_hint/);
  const form = read("src/components/cabinet/admin/plans/plan-form.tsx");
  assert.match(form, /field_is_active/);
  assert.doesNotMatch(read("src/lib/api/admin-plans.ts"), /deleteAdminPlan|method:\s*"DELETE"/);
  assert.doesNotMatch(read("src/app/api/cabinet/admin/plans/[id]/route.ts"), /export async function DELETE/);
});

test("payment, device add-on, promo and merge flows use localized account conflict messages", () => {
  assert.match(read("src/components/cabinet/subscription/device-management-panel.tsx"), /paymentErrorMessage/);
  assert.match(read("src/components/cabinet/subscription/plan-checkout-modal.tsx"), /account_changed_retry|payment_account_changed_error/);
  assert.match(read("src/components/cabinet/subscription/plan-checkout-modal.tsx"), /paymentErrorMessage/);
  assert.match(read("src/components/cabinet/balance/topup-card.tsx"), /paymentErrorMessage/);
  assert.match(read("src/components/cabinet/balance/promo-activate-form.tsx"), /promoActivateErrorKey/);
  assert.match(read("src/lib/promo-activate-error.ts"), /account_changed_retry/);
  assert.match(read("src/components/cabinet/profile/merge-confirm-modal.tsx"), /mergeConfirmErrorKey/);
  assert.match(read("src/components/cabinet/balance/history-list.tsx"), /isBalanceRefundProvider/);
  assert.match(read("src/components/cabinet/notifications-bell.tsx"), /notificationText/);
});

test("unknown provider failures do not claim that no invoice exists", () => {
  for (const language of [ru, en]) {
    for (const path of [
      "subscription.payment_provider_error",
      "subscription.purchase_error",
      "balance.payment_provider_error",
      "balance.topup_error",
    ]) {
      const message = String(at(language, path));
      assert.doesNotMatch(message, /не удалось создать|не смогла создать|failed to create|could not create/i, path);
      assert.match(message, /подтвердить|confirm/i, path);
    }
    for (const path of ["subscription.payment_minimum_error", "balance.payment_minimum_error"]) {
      const message = String(at(language, path));
      assert.match(message, /увеличьте|increase/i, path);
      assert.match(message, /выберите|choose/i, path);
    }
  }
});
