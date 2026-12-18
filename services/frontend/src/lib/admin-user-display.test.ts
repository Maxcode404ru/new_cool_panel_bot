import assert from "node:assert/strict";
import test from "node:test";
import { formatAdminUserDisplayName, formatAdminUserIdentity } from "./admin-user-display.ts";

const openIdOnlyUser = {
  telegram_id: null,
  first_name: null,
  last_name: null,
  openid_display_name: "Yandex Name",
  openid_email: "user@yandex.ru",
};

test("admin user display prefers Telegram profile name and ID when available", () => {
  assert.equal(
    formatAdminUserDisplayName({ ...openIdOnlyUser, first_name: "Telegram", last_name: "User" }),
    "Telegram User",
  );
  assert.equal(formatAdminUserIdentity({ ...openIdOnlyUser, telegram_id: 123456 }), "123456");
});

test("admin user display falls back to OpenID name and email", () => {
  assert.equal(formatAdminUserDisplayName(openIdOnlyUser), "Yandex Name");
  assert.equal(formatAdminUserIdentity(openIdOnlyUser), "user@yandex.ru");
  assert.equal(
    formatAdminUserDisplayName({ ...openIdOnlyUser, openid_display_name: null }),
    "—",
  );
});

test("admin user display uses an em dash only when no identity data exists", () => {
  const user = { ...openIdOnlyUser, openid_display_name: null, openid_email: null };
  assert.equal(formatAdminUserDisplayName(user), "—");
  assert.equal(formatAdminUserIdentity(user), "—");
});
