import assert from "node:assert/strict";
import test from "node:test";
import {
  detectConnectionPlatform,
  isNativeConnectionLink,
  localizedValue,
  nativeConnectionClientName,
  replaceConnectionTemplates,
  safeNativeConnectionLink,
  safeConnectionLink,
  safeSvgDataUri,
} from "./connection-guide.ts";

test("detectConnectionPlatform follows the User-Agent and Remnawave key order", () => {
  const keys = ["ios", "android", "windows", "macos", "linux", "chromeos"];
  assert.equal(detectConnectionPlatform(keys, "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "windows");
  assert.equal(detectConnectionPlatform(keys, "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"), "ios");
  assert.equal(detectConnectionPlatform(keys, "Mozilla/5.0 (X11; Linux x86_64)"), "linux");
  assert.equal(detectConnectionPlatform(keys, "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0)"), "chromeos");
  assert.equal(detectConnectionPlatform(["android_tv", "android"], "Mozilla/5.0 (Linux; Android TV 12)"), "android_tv");
});

test("localizedValue prefers the resolved locale and then configured fallbacks", () => {
  assert.equal(localizedValue({ ru: "Установка", en: "Install" }, "ru"), "Установка");
  assert.equal(localizedValue({ ru: "Установка" }, "en"), "Установка");
});

test("replaceConnectionTemplates only changes documented link placeholders", () => {
  assert.equal(
    replaceConnectionTemplates("happ://import/{{USERNAME}}?url={{SUBSCRIPTION_LINK}}", "https://sub.example/a", "ttx42"),
    "happ://import/ttx42?url=https://sub.example/a"
  );
});

test("safeConnectionLink preserves app schemes and rejects unsafe/external schemes", () => {
  assert.equal(safeConnectionLink("happ://install/{{SUBSCRIPTION_LINK}}", "app", "https://sub.example/a", null), "happ://install/https://sub.example/a");
  assert.equal(safeConnectionLink("javascript:alert(1)", "app", null, null), null);
  assert.equal(safeConnectionLink("/dashboard", "app", null, null), null);
  assert.equal(safeConnectionLink("blob:https://example.test/id", "app", null, null), null);
  assert.equal(safeConnectionLink("happ://install", "external", null, null), null);
});

test("native connection links are separated from ordinary web links", () => {
  assert.equal(isNativeConnectionLink("shadowrocket://add/https://sub.example/a"), true);
  assert.equal(isNativeConnectionLink("https://sub.example/a"), false);
  assert.equal(safeNativeConnectionLink("shadowrocket://add/https://sub.example/a"), "shadowrocket://add/https://sub.example/a");
  assert.equal(safeNativeConnectionLink("https://sub.example/a"), null);
  assert.equal(safeNativeConnectionLink("javascript:alert(1)"), null);
});

test("native connection client names use known labels and safe protocol fallbacks", () => {
  assert.equal(nativeConnectionClientName("shadowrocket://add/https://sub.example/a"), "Shadowrocket");
  assert.equal(nativeConnectionClientName("v2rayng://install"), "v2rayNG");
  assert.equal(nativeConnectionClientName("flclashx://install"), "FlClashX");
  assert.equal(nativeConnectionClientName("custom-vpn://install"), "Custom Vpn");
  assert.equal(nativeConnectionClientName("not a link"), null);
});

test("safeSvgDataUri removes active SVG features without returning raw markup", () => {
  const uri = safeSvgDataUri('<svg onload="alert(1)"><script>alert(2)</script><path style="fill:url(javascript:x)" /></svg>');
  assert.ok(uri?.startsWith("data:image/svg+xml"));
  assert.ok(!decodeURIComponent(uri!.split(",", 2)[1]).includes("script"));
  assert.ok(!decodeURIComponent(uri!.split(",", 2)[1]).includes("onload"));
  assert.ok(!decodeURIComponent(uri!.split(",", 2)[1]).includes("style"));
});
