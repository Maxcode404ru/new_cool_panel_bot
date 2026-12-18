import assert from "node:assert/strict";
import test from "node:test";
import { safeTelegramContactUrl } from "./contact-links.ts";

test("accepts public HTTPS Telegram contact links", () => {
  assert.equal(safeTelegramContactUrl("https://t.me/twentur"), "https://t.me/twentur");
  assert.equal(
    safeTelegramContactUrl(" https://telegram.me/twentur_news?start=1 "),
    "https://telegram.me/twentur_news?start=1",
  );
  assert.equal(safeTelegramContactUrl("https://t.me/+AbCdEf123"), "https://t.me/+AbCdEf123");
});

test("rejects non-Telegram, insecure, credential-bearing and root links", () => {
  for (const value of [
    undefined,
    null,
    42,
    "",
    "   ",
    "http://t.me/twentur",
    "https://example.com/twentur",
    "https://t.me@evil.example/twentur",
    "https://user:pass@t.me/twentur",
    "https://t.me/",
    "https://t.me/twentur#section",
  ]) {
    assert.equal(safeTelegramContactUrl(value), null, `rejects ${JSON.stringify(value)}`);
  }
});
