import assert from "node:assert/strict";
import test from "node:test";
import {
  buildTelegramNativeConnectionRedirectUrl,
  hasTelegramMiniAppInitData,
  hasTelegramMiniAppLaunchParams,
  matchesTelegramSession,
  readTelegramMiniAppIdentity,
  readTelegramMiniAppInitDataFromLaunch,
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

test("readTelegramMiniAppInitDataFromLaunch decodes tgWebAppData from the launch hash", () => {
  const initData = "user=%7B%22id%22%3A42%7D&auth_date=1&hash=valid-signature";
  const encoded = encodeURIComponent(initData);
  assert.equal(
    readTelegramMiniAppInitDataFromLaunch(
      `#tgWebAppData=${encoded}&tgWebAppVersion=8.0&tgWebAppPlatform=ios`,
      null,
    ),
    initData,
  );
  assert.equal(
    readTelegramMiniAppInitDataFromLaunch(`#/login?tgWebAppData=${encoded}`, null),
    initData,
  );
});

test("readTelegramMiniAppInitDataFromLaunch falls back to Telegram stored launch params", () => {
  const initData = "query_id=AAH&user=%7B%22id%22%3A43%7D&hash=stored-signature";
  assert.equal(
    readTelegramMiniAppInitDataFromLaunch(
      "",
      JSON.stringify({ tgWebAppData: initData, tgWebAppVersion: "8.0" }),
    ),
    initData,
  );
  assert.equal(
    readTelegramMiniAppInitDataFromLaunch(
      "#tgWebAppData=hash-preferred&tgWebAppVersion=8.0",
      JSON.stringify({ tgWebAppData: "hash-stored" }),
    ),
    "hash-preferred",
  );
});

test("readTelegramMiniAppInitDataFromLaunch rejects missing or malformed launch data", () => {
  for (const [hash, stored] of [
    ["", null],
    ["#documents", null],
    ["", "not-json"],
    ["", JSON.stringify({ _path: "documents" })],
    ["", JSON.stringify({ tgWebAppData: "" })],
    ["", JSON.stringify({ tgWebAppData: 42 })],
  ] as const) {
    assert.equal(readTelegramMiniAppInitDataFromLaunch(hash, stored), "", `${hash} ${stored}`);
  }
});

test("readTelegramMiniAppIdentity uses launch data when the Telegram script is unavailable", () => {
  const initData = "user=%7B%22id%22%3A42%7D&auth_date=1&hash=valid-signature";
  assert.deepEqual(readTelegramMiniAppIdentity(null, initData), { initData, userId: "42" });
  assert.deepEqual(readTelegramMiniAppIdentity({ initData: "   " }, initData), { initData, userId: "42" });
  assert.deepEqual(
    readTelegramMiniAppIdentity(
      { initData: "user=%7B%22id%22%3A44%7D&hash=script-signature", initDataUnsafe: { user: { id: 44 } } },
      initData,
    ),
    { initData: "user=%7B%22id%22%3A44%7D&hash=script-signature", userId: "44" },
  );
  assert.deepEqual(
    readTelegramMiniAppIdentity(null, "user=%7B%22id%22%3A0%7D&hash=invalid-user"),
    { initData: "user=%7B%22id%22%3A0%7D&hash=invalid-user", userId: null },
  );
});
