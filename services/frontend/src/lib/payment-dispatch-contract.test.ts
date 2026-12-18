import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
const ru = JSON.parse(read("src/locales/ru.json")) as Record<string, unknown>;
const en = JSON.parse(read("src/locales/en.json")) as Record<string, unknown>;

function at(value: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((current, key) => {
    if (!current || typeof current !== "object") return undefined;
    return (current as Record<string, unknown>)[key];
  }, value);
}

function keyPaths(value: unknown, prefix = ""): string[] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [prefix];
  const out: string[] = [];
  for (const [key, child] of Object.entries(value as Record<string, unknown>)) {
    out.push(...keyPaths(child, prefix ? `${prefix}.${key}` : key));
  }
  return out;
}

test("payment locale keys stay in sync and include localized empty state", () => {
  assert.deepEqual(keyPaths(ru).sort(), keyPaths(en).sort());
  for (const path of [
    "balance.payment_methods_empty",
    "subscription.payment_methods_empty",
    "balance.payment_disabled_error",
    "subscription.payment_disabled_error",
    "balance.topup_error",
    "subscription.purchase_error",
    "subscription.payment_account_changed_error",
    "balance.payment_account_changed_error",
  ]) {
    assert.equal(typeof at(ru, path), "string", `ru ${path}`);
    assert.equal(typeof at(en, path), "string", `en ${path}`);
    assert.notEqual(String(at(ru, path)).trim(), "", `ru ${path}`);
    assert.notEqual(String(at(en, path)).trim(), "", `en ${path}`);
  }
});

test("payment dispatch planner owns provider routes and validates catalog selections", () => {
  const source = read("src/lib/payment-dispatch.ts");
  for (const name of [
    "sanitizePaymentMethodCatalog",
    "filterPaymentMethodsForScenario",
    "planTopupDispatch",
    "planPurchaseDispatch",
    "planShortfallDispatch",
    "paymentResponseMatchesProvider",
    "isSupportedPaymentMethodPair",
    "isPaymentMethodSupportedForScenario",
  ]) {
    assert.match(source, new RegExp(`export function ${name}\\(`), name);
  }
  assert.match(source, /case "platega":[\s\S]*?plategaMethodId\(/);
  assert.match(source, /case "heleket":[\s\S]*?isHeleketMethodKey\(/);
  assert.match(source, /case "rollypay":[\s\S]*?isRollyPayMethodKey\(/);
  assert.match(source, /\/api\/cabinet\/balance\/topup\/\$\{provider\}/);
  assert.match(source, /\/api\/cabinet\/subscription\/purchase\/\$\{provider\}/);
  assert.match(source, /\/api\/cabinet\/subscription\/purchase\/topup-shortfall/);
  assert.doesNotMatch(source, /PLATEGA_METHOD_IDS\[/);
  assert.doesNotMatch(source, /default:\s*return\s+invoice\([^)]*platega/);
});

test("topup and checkout components use the shared planner with the current catalog prop", () => {
  const topup = read("src/components/cabinet/balance/topup-card.tsx");
  assert.match(topup, /planTopupDispatch\(/);
  assert.match(topup, /catalog:\s*paymentMethods/);
  assert.match(topup, /filterPaymentMethodsForScenario\(/);
  assert.match(topup, /paymentResponseMatchesProvider\(/);
  assert.match(topup, /payment_methods_empty/);
  assert.doesNotMatch(topup, /PLATEGA_METHOD_IDS/);
  assert.doesNotMatch(topup, /createTopup\(\s*["']platega["']/);
  assert.doesNotMatch(topup, /["']\/api\/cabinet\/balance\/topup\//);

  const checkout = read("src/components/cabinet/subscription/plan-checkout-modal.tsx");
  assert.match(checkout, /planPurchaseDispatch\(/);
  assert.match(checkout, /planShortfallDispatch\(/);
  assert.match(checkout, /catalog:\s*paymentMethods/);
  assert.match(checkout, /filterPaymentMethodsForScenario\(/);
  assert.match(checkout, /paymentResponseMatchesProvider\(/);
  assert.match(checkout, /payment_methods_empty/);
  assert.doesNotMatch(checkout, /PLATEGA_METHOD_IDS/);
  assert.doesNotMatch(checkout, /selectedHeleketCoin/);
  assert.doesNotMatch(checkout, /\?\?\s*["']USDT["']/);
  assert.doesNotMatch(checkout, /\/api\/cabinet\/subscription\/purchase\/(heleket|platega|moxin|2328pay|cispay|anore|rollypay)/);
});

test("catalog consumption and public rendering use runtime sanitization", () => {
  const api = read("src/lib/api/payment-methods.ts");
  assert.match(api, /sanitizePaymentMethodCatalog/);
  assert.match(api, /res\.json\(\)\.catch\(\(\) => null\)|sanitizePaymentMethodCatalog\(/);
  assert.doesNotMatch(api, /return res\.json\(\);/);

  const publicRow = read("src/components/public/payment-methods-row.tsx");
  assert.match(publicRow, /filterPaymentMethodsForScenario\(methods,\s*["']public["']\)/);

  const shortfall = read("src/lib/shortfall-topup-input.ts");
  assert.match(shortfall, /plategaMethodId\(/);
  assert.match(shortfall, /isHeleketMethodKey\(/);
  assert.match(shortfall, /isHeleketCurrency\(/);
});
