import assert from "node:assert/strict";
import test from "node:test";
import {
  BRANDED_QR_MAX_DATA_LENGTH,
  brandedQrPath,
  isPngContentType,
} from "./qr-code.ts";

test("branded QR path keeps the payload URL-encoded and same-origin", () => {
  assert.equal(
    brandedQrPath("https://example.com/sub?token=a b"),
    "/api/branding/qr?data=https%3A%2F%2Fexample.com%2Fsub%3Ftoken%3Da%20b",
  );
});

test("branded QR path accepts the backend-enforced payload bounds only", () => {
  assert.equal(brandedQrPath(""), null);
  assert.notEqual(brandedQrPath("x".repeat(BRANDED_QR_MAX_DATA_LENGTH)), null);
  assert.equal(brandedQrPath("x".repeat(BRANDED_QR_MAX_DATA_LENGTH + 1)), null);
});

test("branded QR proxy accepts only PNG content", () => {
  assert.equal(isPngContentType("image/png"), true);
  assert.equal(isPngContentType("image/png; charset=binary"), true);
  assert.equal(isPngContentType("IMAGE/PNG"), true);
  assert.equal(isPngContentType("image/jpeg"), false);
  assert.equal(isPngContentType(null), false);
});

test("branded QR path includes the resolved theme", () => {
  assert.equal(brandedQrPath("https://example.com", "dark"), "/api/branding/qr?data=https%3A%2F%2Fexample.com&theme=dark");
  assert.equal(brandedQrPath("x", "light"), "/api/branding/qr?data=x&theme=light");
});
