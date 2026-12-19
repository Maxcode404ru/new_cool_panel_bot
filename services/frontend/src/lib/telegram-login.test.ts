import assert from "node:assert/strict";
import test from "node:test";
import {
  buildTelegramLoginCommand,
  buildTelegramLoginDeepLink,
  normalizeTelegramBotUsername,
  publicTelegramLoginBotUsername,
  resolveTelegramLoginSurface,
  resolveTelegramProviderAvailability,
  shouldEnableTelegramLoginCode,
} from "./telegram-login.ts";

test("builds the Telegram start deep link and encodes the login payload", () => {
  assert.equal(
    buildTelegramLoginDeepLink("AB12CD34", "TTXVPNbot"),
    "https://t.me/TTXVPNbot?start=loginAB12CD34",
  );
  assert.equal(
    buildTelegramLoginDeepLink("A&B", "@TTXVPNbot"),
    "https://t.me/TTXVPNbot?start=loginA%26B",
  );
  assert.equal(buildTelegramLoginCommand(" AB12CD34 "), "/login AB12CD34");
});

test("normalizes a bot username and rejects an empty or malformed value", () => {
  assert.equal(normalizeTelegramBotUsername("  @TTXVPNbot "), "TTXVPNbot");
  assert.equal(normalizeTelegramBotUsername("@@TTXVPNbot"), "TTXVPNbot");
  assert.equal(normalizeTelegramBotUsername(""), null);
  assert.equal(normalizeTelegramBotUsername(undefined), null);
  assert.equal(normalizeTelegramBotUsername("bad name"), null);
  assert.equal(buildTelegramLoginDeepLink("AB12CD34", ""), null);
});

test("public login username enables code login only for a valid env value", () => {
  const previous = process.env.NEXT_PUBLIC_BOT_USERNAME;
  try {
    process.env.NEXT_PUBLIC_BOT_USERNAME = "bad name";
    assert.equal(publicTelegramLoginBotUsername(), null);
    process.env.NEXT_PUBLIC_BOT_USERNAME = " @TTXVPNbot ";
    assert.equal(publicTelegramLoginBotUsername(), "TTXVPNbot");
    process.env.NEXT_PUBLIC_BOT_USERNAME = "";
    assert.equal(publicTelegramLoginBotUsername(), null);
  } finally {
    if (previous === undefined) delete process.env.NEXT_PUBLIC_BOT_USERNAME;
    else process.env.NEXT_PUBLIC_BOT_USERNAME = previous;
  }
});

test("shows the code surface only without OAuth or Telegram reachability", () => {
  assert.deepEqual(resolveTelegramLoginSurface(true, true), { surface: "oauth", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(true, null), { surface: "oauth", checking: true });
  assert.deepEqual(resolveTelegramLoginSurface(true, false), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(false, true), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(false, null), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(false, false), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(null, true), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(null, false), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(null, null), { surface: "code", checking: false });
  assert.deepEqual(resolveTelegramLoginSurface(undefined, false), { surface: "code", checking: false });
});

test("enables automatic code requests only for a resolved web code surface with a bot", () => {
  const base = {
    miniAppResolved: true,
    miniApp: false,
    surface: "code" as const,
    hasBotUsername: true,
  };
  assert.equal(shouldEnableTelegramLoginCode(base), true);
  assert.equal(shouldEnableTelegramLoginCode({ ...base, miniAppResolved: false }), false);
  assert.equal(shouldEnableTelegramLoginCode({ ...base, miniApp: true }), false);
  assert.equal(shouldEnableTelegramLoginCode({ ...base, surface: "oauth" }), false);
  assert.equal(shouldEnableTelegramLoginCode({ ...base, hasBotUsername: false }), false);
});

test("reads Telegram availability from a loaded provider list only", () => {
  assert.equal(resolveTelegramProviderAvailability(null), null);
  assert.equal(resolveTelegramProviderAvailability(undefined), null);
  assert.equal(resolveTelegramProviderAvailability([{ provider: "google", available: true }]), false);
  assert.equal(
    resolveTelegramProviderAvailability([{ provider: "telegram", available: true }]),
    true,
  );
  assert.equal(
    resolveTelegramProviderAvailability([{ provider: "telegram", available: false }]),
    false,
  );
});
