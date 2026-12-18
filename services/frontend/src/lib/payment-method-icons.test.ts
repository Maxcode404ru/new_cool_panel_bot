import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";

const manifest = JSON.parse(
  readFileSync(new URL("../../scripts/assets.manifest.json", import.meta.url), "utf8"),
) as { assetVersion: string; assets: Record<string, string> };
const assets = Object.fromEntries(
  Object.entries(manifest.assets).map(([key, path]) => [key, `/${path}?v=${encodeURIComponent(manifest.assetVersion)}`]),
);

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "@/lib/assets") {
      const source = `export const ASSETS = ${JSON.stringify(assets)};`;
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

const { getPaymentMethodIcon } = await import("./payment-method-icons.ts");

test("payment icons use the raw supplied SVG assets without card backgrounds", () => {
  assert.deepEqual(
    {
      paymentSbp: manifest.assets.paymentSbp,
      paymentMir: manifest.assets.paymentMir,
      paymentVisa: manifest.assets.paymentVisa,
      paymentTether: manifest.assets.paymentTether,
      paymentStars: manifest.assets.paymentStars,
    },
    {
      paymentSbp: "assets/icons/payment/sbp.svg",
      paymentMir: "assets/icons/payment/mir.svg",
      paymentVisa: "assets/icons/payment/visa.svg",
      paymentTether: "assets/icons/payment/tether.svg",
      paymentStars: "assets/icons/payment/stars.svg",
    },
  );
  for (const path of Object.values(manifest.assets).filter((value) => value.startsWith("assets/icons/payment/"))) {
    const source = readFileSync(new URL(`../../public/${path}`, import.meta.url), "utf8");
    assert.doesNotMatch(source, /M432 112H80/, path);
  }
});

test("maps canonical payment methods to their local brand icons", () => {
  for (const key of ["paymentSbp", "paymentMir", "paymentVisa", "paymentTether", "paymentStars"] as const) {
    assert.match(assets[key], /^\/assets\/icons\/payment\/.+\.svg\?v=.+$/);
  }
  assert.equal(getPaymentMethodIcon("platega", "sbp", "SBP"), assets.paymentSbp);
  assert.equal(getPaymentMethodIcon("anore", "sbp", "СБП QR-код"), assets.paymentSbp);
  assert.equal(getPaymentMethodIcon("platega", "card_mir", "CARD MIR"), assets.paymentMir);
  assert.equal(getPaymentMethodIcon("stars", "stars", "STARS"), assets.paymentStars);
  assert.equal(getPaymentMethodIcon("heleket", "crypto", "CRYPTO"), assets.paymentTether);
  assert.equal(getPaymentMethodIcon("", "crypto", "USDT"), assets.paymentTether);
});

test("uses the Visa icon for World Card methods", () => {
  assert.equal(getPaymentMethodIcon("platega", "world_card", "World Card"), assets.paymentVisa);
  assert.equal(getPaymentMethodIcon("platega", "card", "World Card"), assets.paymentVisa);
  assert.equal(getPaymentMethodIcon("platega", "card", ""), assets.paymentVisa);
  assert.equal(getPaymentMethodIcon("", "", "World Card"), assets.paymentVisa);
  assert.equal(getPaymentMethodIcon("", "", "MasterCard"), assets.paymentVisa);
  assert.equal(getPaymentMethodIcon("", "", "Visa/MasterCard card"), assets.paymentVisa);
  assert.equal(getPaymentMethodIcon("", "", "Карта мира"), assets.paymentVisa);
});

test("keeps CARD MIR distinct from Visa and returns null for unknown methods", () => {
  assert.equal(getPaymentMethodIcon("anore", "card_mir", "CARD MIR"), assets.paymentMir);
  assert.equal(getPaymentMethodIcon("", "yoomoney", "YOOMONEY"), null);
});
