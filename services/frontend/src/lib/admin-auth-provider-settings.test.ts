import assert from "node:assert/strict";
import test from "node:test";
import {
  ADMIN_AUTH_PROVIDER_LABEL_KEYS,
  MANAGEABLE_AUTH_PROVIDERS,
  orderAdminAuthProviders,
  supportedAdminAuthProviders,
  type AdminProviderOut,
} from "./admin-auth-provider-settings.ts";

function provider(name: string): AdminProviderOut {
  return {
    provider: name,
    source: "database",
    enabled: false,
    client_id: null,
    client_secret_configured: false,
    sole_login_users_count: 0,
  };
}

test("Telegram is the first manageable provider and has a label key", () => {
  assert.equal(MANAGEABLE_AUTH_PROVIDERS[0], "telegram");
  assert.equal(ADMIN_AUTH_PROVIDER_LABEL_KEYS.telegram, "provider_telegram");
});

test("orders Telegram first without inventing providers the backend omitted", () => {
  const ordered = orderAdminAuthProviders([
    provider("github"),
    provider("telegram"),
    provider("google"),
  ]).map((item) => item.provider);
  assert.deepEqual(ordered, ["telegram", "google", "github"]);
  assert.deepEqual(
    orderAdminAuthProviders([provider("google"), provider("yandex")]).map((item) => item.provider),
    ["google", "yandex"],
  );
  assert.deepEqual(supportedAdminAuthProviders([provider("google")]), [provider("google")]);
});

test("keeps unknown providers after known ones and filters them from the panel", () => {
  const input = [provider("future"), provider("github"), provider("telegram")];
  assert.deepEqual(
    orderAdminAuthProviders(input).map((item) => item.provider),
    ["telegram", "github", "future"],
  );
  assert.deepEqual(
    supportedAdminAuthProviders(input).map((item) => item.provider),
    ["telegram", "github"],
  );
});
