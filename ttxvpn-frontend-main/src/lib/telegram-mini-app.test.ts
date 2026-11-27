import assert from "node:assert/strict";
import test from "node:test";
import {
  buildTelegramNativeConnectionRedirectUrl,
  hasTelegramMiniAppInitData,
  hasTelegramMiniAppLaunchParams,
  matchesTelegramSession,
  readTelegramMiniAppIdentity,
} from "./telegram-mini-app.ts";

test("readTelegramMiniAppIdentity preserves signed initData and normalizes the Telegram user id", () => {
  assert.deepEqual(
    readTelegramMiniAppIdentity({
      initData: "user=%7B%22id%22%3A42%7D&hash=valid-signature",
      initDataUnsafe: { user: { id: 42 } },
    }),
    {
      initData: "user=%7B%22id%22%3A42%7D&hash=valid-signature",
      userId: "42",
    },
  );
});

test("hasTelegramMiniAppInitData requires a non-empty signed payload", () => {
  assert.equal(hasTelegramMiniAppInitData({ initData: "   " }), false);
  assert.equal(hasTelegramMiniAppInitData(undefined), false);
  assert.equal(hasTelegramMiniAppInitData({ initData: "hash=valid-signature" }), true);
});

test("matchesTelegramSession accepts only the same known Telegram identity", () => {
  assert.equal(matchesTelegramSession(42, "42"), true);
  assert.equal(matchesTelegramSession(42, "43"), false);
  assert.equal(matchesTelegramSession(null, "42"), false);
  assert.equal(matchesTelegramSession(42, null), false);
});

test("matchesTelegramSession rejects invalid Telegram user IDs", () => {
  assert.equal(readTelegramMiniAppIdentity({ initData: "signed", initDataUnsafe: { user: { id: 0 } } }).userId, null);
  assert.equal(readTelegramMiniAppIdentity({ initData: "signed", initDataUnsafe: { user: { id: "-1" } } }).userId, null);
  assert.equal(readTelegramMiniAppIdentity({ initData: "signed", initDataUnsafe: { user: { id: "42.0" } } }).userId, null);
});

test("native connection redirect keeps the target in the URL fragment", () => {
  const redirect = buildTelegramNativeConnectionRedirectUrl(
    "shadowrocket://add/https://sub.example/a#ttx42",
    "https://vpn.twentur.com",
    "FlClashX",
  );
  const url = new URL(redirect);
  assert.equal(url.pathname, "/subscription/open");
  const params = new URLSearchParams(url.hash.slice(1));
  assert.equal(params.get("url"), "shadowrocket://add/https://sub.example/a#ttx42");
  assert.equal(params.get("client"), "FlClashX");
});

test("hasTelegramMiniAppLaunchParams detects Telegram launch parameters in the URL hash", () => {
  assert.equal(hasTelegramMiniAppLaunchParams("#tgWebAppData=query_id%3D1&tgWebAppVersion=8.0", null), true);
  assert.equal(hasTelegramMiniAppLaunchParams("#/login?tgWebAppPlatform=ios", null), true);
  assert.equal(hasTelegramMiniAppLaunchParams("#section&tgWebAppVersion=8.0", null), true);
});

test("hasTelegramMiniAppLaunchParams detects launch parameters stored by the Telegram script", () => {
  assert.equal(
    hasTelegramMiniAppLaunchParams("", JSON.stringify({ tgWebAppData: "signed", tgWebAppVersion: "8.0" })),
    true,
  );
});

test("hasTelegramMiniAppLaunchParams ignores regular browser hashes and invalid storage", () => {
  assert.equal(hasTelegramMiniAppLaunchParams("", null), false);
  assert.equal(hasTelegramMiniAppLaunchParams("#documents", null), false);
  assert.equal(hasTelegramMiniAppLaunchParams("#mytgWebAppData=1", null), false);
  assert.equal(hasTelegramMiniAppLaunchParams("", JSON.stringify({ _path: "documents" })), false);
  assert.equal(hasTelegramMiniAppLaunchParams("", "not-json"), false);
  assert.equal(hasTelegramMiniAppLaunchParams("", "null"), false);
});
