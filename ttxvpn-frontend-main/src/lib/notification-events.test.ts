import assert from "node:assert/strict";
import test from "node:test";
import { ADMIN_NOTIFICATION_EVENT_KEYS, visibleNotificationEventKeys } from "./notification-events.ts";

const requiredEvents = Object.fromEntries(ADMIN_NOTIFICATION_EVENT_KEYS.map((key) => [key, true]));

test("payment dispute toggle appears when the backend returns the event", () => {
  assert.deepEqual(
    visibleNotificationEventKeys({ ...requiredEvents, payment_dispute: false }),
    [...ADMIN_NOTIFICATION_EVENT_KEYS, "payment_dispute"],
  );
  assert.ok(visibleNotificationEventKeys({ ...requiredEvents, payment_dispute: true }).includes("payment_dispute"));
});

test("payment dispute toggle is hidden for an older backend that would reject the key", () => {
  assert.deepEqual(visibleNotificationEventKeys(requiredEvents), [...ADMIN_NOTIFICATION_EVENT_KEYS]);
});

test("unknown backend event keys do not produce toggles", () => {
  const keys = visibleNotificationEventKeys({ ...requiredEvents, referral_reward: true, update_available: false });
  assert.deepEqual(keys, [...ADMIN_NOTIFICATION_EVENT_KEYS]);
});

test("settings defaults never add the payment dispute key that an older backend rejects", async () => {
  const { cloneNotificationSettings, DEFAULT_ADMIN_NOTIFICATION_SETTINGS } = await import("./admin-settings-defaults.ts");
  assert.equal("payment_dispute" in cloneNotificationSettings(null).events, false);
  const fromBackend = cloneNotificationSettings({
    ...DEFAULT_ADMIN_NOTIFICATION_SETTINGS,
    events: { ...DEFAULT_ADMIN_NOTIFICATION_SETTINGS.events, payment_dispute: false },
  });
  assert.equal(fromBackend.events.payment_dispute, false);
});
