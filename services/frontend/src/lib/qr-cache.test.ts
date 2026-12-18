import assert from "node:assert/strict";
import test from "node:test";
import {
  clearQrCache,
  QR_CACHE_LIMIT,
  readQrCache,
  writeQrCache,
} from "./qr-cache.ts";

test("caches one branded QR image per URL", () => {
  clearQrCache();
  assert.equal(readQrCache("https://t.me/bot?start=loginONE"), null);
  writeQrCache("https://t.me/bot?start=loginONE", "data:image/png;base64,one");
  assert.equal(readQrCache("https://t.me/bot?start=loginONE"), "data:image/png;base64,one");
  assert.equal(readQrCache("https://t.me/bot?start=loginTWO"), null);
  clearQrCache();
});

test("evicts the oldest entry when the cache is full", () => {
  clearQrCache();
  for (let index = 0; index <= QR_CACHE_LIMIT; index += 1) {
    writeQrCache(`url-${index}`, `data-${index}`);
  }
  assert.equal(readQrCache("url-0"), null);
  assert.equal(readQrCache("url-1"), "data-1");
  assert.equal(readQrCache(`url-${QR_CACHE_LIMIT}`), `data-${QR_CACHE_LIMIT}`);
  clearQrCache();
});
