import test from "node:test";
import assert from "node:assert/strict";
import { extractGiftCode, giftActivationMetrics, giftDurationDays, isBalanceRefundNotification, isGiftNotification } from "./gift.ts";

test("detects gift notification types", () => {
  assert.equal(isGiftNotification("gift_purchased"), true);
  assert.equal(isGiftNotification("gift_activated"), true);
  assert.equal(isGiftNotification("gift_refunded"), false);
  assert.equal(isBalanceRefundNotification("gift_refunded"), true);
  assert.equal(isBalanceRefundNotification("payment_refunded"), true);
  assert.equal(isBalanceRefundNotification("gift_purchased"), false);
  assert.equal(isGiftNotification("ticket_reply"), false);
  assert.equal(isGiftNotification("gift"), false);
});

test("extracts only canonical gift codes from notification text", () => {
  assert.equal(
    extractGiftCode("Подарок на тариф «PLUS» на 30 дн. Код: GIFT-AB12CD34EF56GH. Активируйте его в разделе «Промокод»."),
    "GIFT-AB12CD34EF56GH",
  );
  assert.equal(extractGiftCode("Код: GIFT-AB12CD34EF56G"), null);
  assert.equal(extractGiftCode("Код: GIFT-AB12CD34EF56GHI"), null);
  assert.equal(extractGiftCode("Код: gift-ab12cd34ef56gh"), null);
  assert.equal(extractGiftCode(null), null);
});

test("uses paid gift duration when the original catalog period was removed", () => {
  assert.equal(giftDurationDays({ duration_days: 30, period_id: null }, { duration_days: 30 }), 30);
  assert.equal(giftDurationDays({ duration_days: 30, period_id: null }), 30);
  assert.equal(giftDurationDays({ duration_days: 30, period_id: null }, { duration_days: 45 }), 45);
  assert.equal(giftDurationDays({ duration_days: 0, period_id: null }), 0);
});

test("gift activation keeps paid duration and devices from the change payload", () => {
  assert.deepEqual(
    giftActivationMetrics(
      { period_id: null, duration_days: 30 },
      { duration_days: 30, device_addon_quantity: 3, resulting_device_addon_count: 4 },
    ),
    { durationDays: 30, deviceAddonQuantity: 3, resultingDeviceAddonCount: 4 },
  );
});
