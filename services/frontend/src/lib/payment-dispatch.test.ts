import assert from "node:assert/strict";
import test from "node:test";
import type { PublicPaymentMethod, PublicPaymentMethodOption } from "./api/payment-methods.ts";
import {
  PAYMENT_METHOD_PROVIDERS,
  filterPaymentMethodsForScenario,
  isPaymentMethodProvider,
  isPaymentMethodSupportedForScenario,
  isSupportedPaymentMethodPair,
  paymentResponseMatchesProvider,
  planPurchaseDispatch,
  planShortfallDispatch,
  planTopupDispatch,
  sanitizePaymentMethodCatalog,
  type PaymentMethodProvider,
} from "./payment-dispatch.ts";
import { PLATEGA_METHOD_IDS, isPlategaMethodId, plategaMethodId } from "./payment-method-utils.ts";
import {
  HELEKET_METHOD_KEY,
  isHeleketCurrency,
  isHeleketMethodKey,
  parseHeleketPurchaseInput,
  parseHeleketTopupInput,
} from "./heleket-payment.ts";
import {
  parsePlategaPurchaseInput,
  parsePlategaTopupInput,
} from "./platega-payment.ts";
import { parseShortfallTopupInput } from "./shortfall-topup-input.ts";
import {
  canonicalRollyPayMethodKey,
  parseRollyPayPurchaseInput,
  parseRollyPayTopupInput,
} from "./rollypay-payment.ts";

function option(optionKey: string): PublicPaymentMethodOption {
  return { option_key: optionKey, display_name: optionKey, min_amount_rub: 0 };
}

function method(
  provider: PaymentMethodProvider,
  methodKey: string,
  options: PublicPaymentMethodOption[] = [],
): PublicPaymentMethod {
  return {
    provider,
    method_key: methodKey,
    display_name: `${provider} ${methodKey}`.toUpperCase(),
    display_name_ru: `${provider} ${methodKey}`.toUpperCase(),
    display_name_en: `${provider} ${methodKey}`.toUpperCase(),
    min_amount_rub: 0,
    markup_percent: "0",
    priority: 1,
    options,
  };
}

const helekMethod = () => method("heleket", "crypto", [option("USDT:TRC20"), option("USDT:TON")]);

const SUPPORT_MATRIX: Record<PaymentMethodProvider, readonly string[]> = {
  heleket: ["crypto"],
  platega: ["sbp", "card_mir", "crypto"],
  moxin: ["sbp", "crypto"],
  "2328pay": ["crypto"],
  cispay: ["sbp", "card_mir", "crypto"],
  anore: ["sbp", "card_mir", "yoomoney", "crypto"],
  rollypay: ["sbp", "card_mir", "crypto"],
  stars: ["stars"],
};

const INVALID_PAIRS: [unknown, unknown][] = [
  ["heleket", "sbp"],
  ["heleket", "card_mir"],
  ["heleket", "yoomoney"],
  ["heleket", "stars"],
  ["platega", "yoomoney"],
  ["platega", "stars"],
  ["platega", "ru_card"],
  ["platega", "card"],
  ["platega", "mir_card"],
  ["platega", "world_card"],
  ["platega", "erip"],
  ["platega", "toString"],
  ["platega", "constructor"],
  ["platega", "__proto__"],
  ["platega", "hasOwnProperty"],
  ["moxin", "card_mir"],
  ["moxin", "yoomoney"],
  ["moxin", "stars"],
  ["2328pay", "sbp"],
  ["2328pay", "card_mir"],
  ["2328pay", "stars"],
  ["cispay", "yoomoney"],
  ["cispay", "stars"],
  ["cispay", "ru_card"],
  ["cispay", "mir_card"],
  ["cispay", "card"],
  ["anore", "world_card"],
  ["anore", "stars"],
  ["anore", "card"],
  ["anore", "mir_card"],
  ["rollypay", "yoomoney"],
  ["rollypay", "stars"],
  ["rollypay", "card"],
  ["rollypay", "mir_card"],
  ["stars", "sbp"],
  ["stars", "crypto"],
  ["unknown", "sbp"],
  ["pay2328", "crypto"],
  ["datagio", "sbp"],
  ["telegram_stars", "stars"],
  ["toString", "sbp"],
  ["__proto__", "sbp"],
  [null, "sbp"],
  ["platega", null],
  ["platega", 2],
  [undefined, undefined],
];

test("catalog pair validation follows the provider matrix and safe own-property lookups", () => {
  assert.deepEqual([...PAYMENT_METHOD_PROVIDERS], [
    "heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay", "stars",
  ]);
  for (const provider of Object.keys(SUPPORT_MATRIX) as PaymentMethodProvider[]) {
    assert.equal(isPaymentMethodProvider(provider), true, provider);
    for (const methodKey of SUPPORT_MATRIX[provider]) {
      assert.equal(isSupportedPaymentMethodPair(provider, methodKey), true, `${provider}/${methodKey}`);
      for (const scenario of ["topup", "purchase", "public"] as const) {
        assert.equal(
          isPaymentMethodSupportedForScenario(provider, methodKey, scenario),
          true,
          `${provider}/${methodKey} ${scenario}`,
        );
      }
      const supportedElsewhere = provider !== "stars";
      assert.equal(isPaymentMethodSupportedForScenario(provider, methodKey, "gift"), supportedElsewhere);
      assert.equal(isPaymentMethodSupportedForScenario(provider, methodKey, "shortfall"), supportedElsewhere);
    }
  }
  for (const [provider, methodKey] of INVALID_PAIRS) {
    assert.equal(isSupportedPaymentMethodPair(provider, methodKey), false, `${String(provider)}/${String(methodKey)}`);
    for (const scenario of ["topup", "purchase", "gift", "shortfall", "public"] as const) {
      assert.equal(isPaymentMethodSupportedForScenario(provider, methodKey, scenario), false);
    }
  }
  assert.equal(isPaymentMethodSupportedForScenario("platega", "sbp", "unknown"), false);
});

test("catalog sanitization rejects malformed entries and keeps only safe provider/method pairs", () => {
  const raw = [
    { provider: "platega", method_key: "sbp", options: [null, 1, { option_key: "" }, option("USDT")] },
    method("platega", "ru_card"),
    method("platega", "toString"),
    method("rollypay", "card"),
    method("rollypay", "yoomoney"),
    method("moxin", "card_mir"),
    method("unknown" as PaymentMethodProvider, "sbp"),
    method("heleket", "crypto", []),
    method("heleket", "crypto", [option("BTC")]),
    method("heleket", "sbp", [option("USDT")]),
    method("heleket", "crypto", [option("BTC"), option("USDT:TRC20")]),
    method("stars", "stars"),
    method("anore", "yoomoney"),
    { provider: "moxin", method_key: "sbp" },
    null,
    1,
    "method",
    [],
    { provider: "platega", method_key: null },
    { provider: "anore", method_key: "sbp", display_name: 123 },
    { provider: "cispay", method_key: "sbp", options: "USDT" },
  ];
  const sanitized = sanitizePaymentMethodCatalog(raw);
  assert.deepEqual(sanitized.map((item) => `${item.provider}/${item.method_key}`), [
    "platega/sbp",
    "heleket/crypto",
    "stars/stars",
    "anore/yoomoney",
    "moxin/sbp",
  ]);
  const heleket = sanitized.find((item) => item.provider === "heleket");
  assert.deepEqual(heleket?.options.map((entry) => entry.option_key), ["USDT:TRC20"]);
  const platega = sanitized.find((item) => item.provider === "platega" && item.method_key === "sbp");
  assert.deepEqual(platega?.options.map((entry) => entry.option_key), ["USDT"]);
  assert.equal(sanitized.find((item) => item.provider === "moxin")?.display_name, "");
  for (const value of [null, undefined, {}, "methods", 42, true]) {
    assert.deepEqual(sanitizePaymentMethodCatalog(value), []);
    assert.deepEqual(filterPaymentMethodsForScenario(value, "public"), []);
  }

  const topup = filterPaymentMethodsForScenario(raw, "topup").map((item) => `${item.provider}/${item.method_key}`);
  assert.ok(topup.includes("platega/sbp"));
  assert.ok(topup.includes("heleket/crypto"));
  assert.ok(topup.includes("stars/stars"));
  assert.ok(!topup.some((pair) => pair.includes("ru_card") || pair.includes("toString") || pair.includes("yoomoney") && pair.startsWith("rollypay")));
  assert.ok(!topup.includes("moxin/card_mir"));
  assert.ok(!topup.includes("heleket/sbp"));

  const publicMethods = filterPaymentMethodsForScenario(raw, "public").map((item) => `${item.provider}/${item.method_key}`);
  assert.ok(publicMethods.includes("stars/stars"));
  for (const scenario of ["gift", "shortfall"] as const) {
    const filtered = filterPaymentMethodsForScenario(raw, scenario).map((item) => `${item.provider}/${item.method_key}`);
    assert.ok(!filtered.includes("stars/stars"), scenario);
    assert.ok(filtered.includes("platega/sbp"), scenario);
    assert.ok(filtered.includes("heleket/crypto"), scenario);
  }

  const unsuitable = [
    method("platega", "ru_card"),
    method("platega", "toString"),
    method("rollypay", "yoomoney"),
    method("moxin", "card_mir"),
    method("heleket", "crypto", []),
    method("unknown" as PaymentMethodProvider, "sbp"),
    { provider: "anore", method_key: "sbp", display_name: null },
  ];
  for (const scenario of ["topup", "purchase", "gift", "shortfall", "public"] as const) {
    assert.deepEqual(filterPaymentMethodsForScenario(unsuitable, scenario), [], scenario);
  }
});

test("PLATEGA_METHOD_IDS keeps its exact shape and ignores inherited or legacy keys", () => {
  assert.deepEqual(PLATEGA_METHOD_IDS, { sbp: 2, card_mir: 11, crypto: 13 });
  assert.equal(plategaMethodId("sbp"), 2);
  assert.equal(plategaMethodId("card_mir"), 11);
  assert.equal(plategaMethodId("crypto"), 13);
  for (const invalid of [
    "ru_card", "card", "mir_card", "world_card", "erip", "stars", "yoomoney",
    "toString", "constructor", "__proto__", "hasOwnProperty", "", null, undefined, 2,
  ]) {
    assert.equal(plategaMethodId(invalid), null, String(invalid));
  }
  for (const valid of [2, 11, 13]) assert.equal(isPlategaMethodId(valid), true);
  for (const invalid of [0, 1, 3, 12, 99, 2.5, "2", null, undefined, NaN, Infinity]) {
    assert.equal(isPlategaMethodId(invalid), false, String(invalid));
  }
});

test("Heleket helpers accept only crypto and explicit USDT currencies/options", () => {
  assert.equal(HELEKET_METHOD_KEY, "crypto");
  assert.equal(isHeleketMethodKey("crypto"), true);
  for (const invalid of ["sbp", "card_mir", "USDT", "toString", null, undefined, 1]) {
    assert.equal(isHeleketMethodKey(invalid), false);
  }
  for (const valid of ["USDT", "usdt", "USDT:TRC20", "USDT:TON"]) {
    assert.equal(isHeleketCurrency(valid), true, valid);
  }
  for (const invalid of ["", "  ", "BTC", "USDT:", " USDT", "USDT:TRC20 ", null, undefined, 1, {}]) {
    assert.equal(isHeleketCurrency(invalid), false, String(invalid));
  }
  assert.equal(isHeleketCurrency(`USDT:${"A".repeat(27)}`), true);
  assert.equal(isHeleketCurrency(`USDT:${"A".repeat(28)}`), false);
});

test("RollyPay canonical parser ignores inherited alias prototype keys", () => {
  for (const key of ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf"]) {
    assert.equal(canonicalRollyPayMethodKey(key), null, key);
    assert.equal(parseRollyPayTopupInput({ amount: "100.00", payment_method: key }), null, key);
    assert.equal(parseRollyPayPurchaseInput({ plan_id: 1, period_id: 2, payment_method: key }), null, key);
  }
});

test("strict Platega and Heleket request parsers reject invalid input before upstream calls", () => {
  for (const methodId of [2, 11, 13]) {
    assert.deepEqual(parsePlategaTopupInput({ amount: 100.5, method_id: methodId }), { amount: 100.5, method_id: methodId });
    assert.deepEqual(
      parsePlategaPurchaseInput({
        plan_id: 2, period_id: 3, method_id: methodId, device_addon_quantity: 1, is_gift: true,
      }),
      { plan_id: 2, period_id: 3, method_id: methodId, device_addon_quantity: 1, is_gift: true },
    );
  }
  for (const invalid of [
    null, [], {}, { amount: 100 }, { amount: 100, method_id: null },
    { amount: 100, method_id: 1 }, { amount: 100, method_id: 3 }, { amount: 100, method_id: 12 },
    { amount: 100, method_id: "2" }, { amount: 100, method_id: 2.5 },
    { amount: "100.00", method_id: 2 }, { amount: 0, method_id: 2 }, { amount: -1, method_id: 2 },
  ]) {
    assert.equal(parsePlategaTopupInput(invalid), null, JSON.stringify(invalid));
  }
  for (const invalid of [
    { plan_id: 2, period_id: 3 },
    { plan_id: 2, period_id: 3, method_id: 3 },
    { plan_id: 0, period_id: 3, method_id: 2 },
    { plan_id: 2, period_id: "3", method_id: 2 },
    { plan_id: 2, period_id: 3, method_id: 2, device_addon_quantity: -1 },
    { plan_id: 2, period_id: 3, method_id: 2, is_gift: "yes" },
  ]) {
    assert.equal(parsePlategaPurchaseInput(invalid), null, JSON.stringify(invalid));
  }

  assert.deepEqual(parseHeleketTopupInput({ amount: 100.5, currency: "USDT" }), { amount: 100.5, currency: "USDT" });
  assert.deepEqual(
    parseHeleketPurchaseInput({
      plan_id: 2, period_id: 3, currency: "USDT", device_addon_quantity: 1, is_gift: true,
    }),
    { plan_id: 2, period_id: 3, currency: "USDT", device_addon_quantity: 1, is_gift: true },
  );
  for (const invalid of [
    null, [], {}, { amount: 100 }, { amount: 100, currency: null }, { amount: 100, currency: "" },
    { amount: 100, currency: "BTC" }, { amount: 100, currency: 1 },
    { amount: "100.00", currency: "USDT" }, { amount: 0, currency: "USDT" }, { amount: -1, currency: "USDT" },
  ]) {
    assert.equal(parseHeleketTopupInput(invalid), null, JSON.stringify(invalid));
  }
  for (const invalid of [
    { plan_id: 2, period_id: 3 },
    { plan_id: 2, period_id: 3, currency: "BTC" },
    { plan_id: 0, period_id: 3, currency: "USDT" },
    { plan_id: 2, period_id: 3, currency: "USDT", device_addon_quantity: 0.5 },
    { plan_id: 2, period_id: 3, currency: "USDT", is_gift: 1 },
  ]) {
    assert.equal(parseHeleketPurchaseInput(invalid), null, JSON.stringify(invalid));
  }
});

test("shortfall parser rejects arbitrary Platega/Heleket methods and requires explicit Heleket USDT", () => {
  const base = {
    plan_id: 10,
    period_id: 20,
    payment_provider: "platega",
    payment_method: "crypto",
  };
  assert.deepEqual(parseShortfallTopupInput(base), base);
  for (const methodKey of ["ru_card", "card", "mir_card", "world_card", "erip", "toString", "constructor", "__proto__", "unknown", ""]) {
    assert.equal(
      parseShortfallTopupInput({ ...base, payment_method: methodKey }),
      null,
      `platega/${methodKey}`,
    );
  }
  for (const methodKey of ["sbp", "card_mir", "yoomoney", "stars", "toString", null, 2]) {
    assert.equal(
      parseShortfallTopupInput({
        ...base, payment_provider: "heleket", payment_method: methodKey, payment_currency: "USDT",
      }),
      null,
      `heleket/${String(methodKey)}`,
    );
  }
  assert.equal(
    parseShortfallTopupInput({ ...base, payment_provider: "heleket", payment_method: "crypto" }),
    null,
  );
  assert.equal(
    parseShortfallTopupInput({
      ...base, payment_provider: "heleket", payment_method: "crypto", payment_currency: "BTC",
    }),
    null,
  );
  assert.deepEqual(
    parseShortfallTopupInput({
      ...base,
      payment_provider: "heleket",
      payment_method: "crypto",
      payment_currency: "USDT",
      is_gift: true,
    }),
    {
      plan_id: 10,
      period_id: 20,
      payment_provider: "heleket",
      payment_method: "crypto",
      payment_currency: "USDT",
      is_gift: true,
    },
  );
  assert.equal(parseShortfallTopupInput({ ...base, payment_provider: "stars", payment_method: "stars" }), null);
  assert.equal(parseShortfallTopupInput({ ...base, payment_provider: "rollypay", payment_method: "yoomoney" }), null);
  assert.deepEqual(
    parseShortfallTopupInput({ ...base, payment_provider: "rollypay", payment_method: "card" }),
    { ...base, payment_provider: "rollypay", payment_method: "card_mir" },
  );
});

test("topup dispatch plans map every supported provider/method without implicit fallback", () => {
  const catalog = Object.entries(SUPPORT_MATRIX).flatMap(([provider, keys]) =>
    keys.map((methodKey) => provider === "heleket"
      ? helekMethod()
      : method(provider as PaymentMethodProvider, methodKey)),
  );
  const expectedRoutes: Record<string, string> = {
    heleket: "/api/cabinet/balance/topup/heleket",
    platega: "/api/cabinet/balance/topup/platega",
    moxin: "/api/cabinet/balance/topup/moxin",
    "2328pay": "/api/cabinet/balance/topup/2328pay",
    cispay: "/api/cabinet/balance/topup/cispay",
    anore: "/api/cabinet/balance/topup/anore",
    rollypay: "/api/cabinet/balance/topup/rollypay",
  };
  for (const provider of Object.keys(expectedRoutes) as Exclude<PaymentMethodProvider, "stars">[]) {
    for (const methodKey of SUPPORT_MATRIX[provider]) {
      const selected = catalog.find((item) => item.provider === provider && item.method_key === methodKey);
      assert.ok(selected, `${provider}/${methodKey}`);
      const plan = planTopupDispatch({
        catalog,
        method: selected,
        option: provider === "heleket" ? selected.options[1] : null,
        amount: 125.5,
      });
      assert.ok(plan && plan.kind === "invoice", `${provider}/${methodKey}`);
      assert.equal(plan.provider, provider);
      assert.equal(plan.route, expectedRoutes[provider]);
      if (provider === "heleket") {
        assert.deepEqual(plan.body, { amount: 125.5, currency: "USDT" });
      } else if (provider === "platega") {
        assert.deepEqual(plan.body, {
          amount: 125.5,
          method_id: PLATEGA_METHOD_IDS[methodKey],
        });
        assert.equal(typeof (plan.body as { method_id: unknown }).method_id, "number");
      } else if (provider === "moxin") {
        assert.deepEqual(plan.body, { amount: "125.50", method_key: methodKey });
      } else if (provider === "2328pay") {
        assert.deepEqual(plan.body, { amount: "125.50" });
      } else {
        assert.deepEqual(plan.body, { amount: "125.50", payment_method: methodKey });
      }
    }
  }

  const stars = catalog.find((item) => item.provider === "stars")!;
  assert.deepEqual(
    planTopupDispatch({ catalog, method: stars, option: null, amount: 100 }),
    { kind: "stars", provider: "stars", route: null, body: null },
  );

  const plategaSbp = catalog.find((item) => item.provider === "platega" && item.method_key === "sbp")!;
  assert.equal(planTopupDispatch({ catalog, method: { ...plategaSbp, method_key: "ru_card" }, option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog, method: { ...plategaSbp, method_key: "toString" }, option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog, method: { ...plategaSbp, method_key: "__proto__" }, option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog, method: { ...plategaSbp, method_key: "stars" }, option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog, method: plategaSbp, option: null, amount: 0 }), null);
  assert.equal(planTopupDispatch({ catalog, method: plategaSbp, option: null, amount: "100" }), null);
  assert.equal(planTopupDispatch({ catalog, method: null, option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog: null, method: plategaSbp, option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog: [plategaSbp], method: method("moxin", "sbp"), option: null, amount: 100 }), null);
  assert.equal(planTopupDispatch({ catalog: [plategaSbp], method: method("rollypay", "yoomoney"), option: null, amount: 100 }), null);

  const heleket = helekMethod();
  const heleketCatalog = [heleket];
  assert.equal(
    planTopupDispatch({ catalog: heleketCatalog, method: heleket, option: null, amount: 100 }),
    null,
  );
  assert.equal(
    planTopupDispatch({ catalog: heleketCatalog, method: heleket, option: option("BTC"), amount: 100 }),
    null,
  );
  assert.equal(
    planTopupDispatch({ catalog: heleketCatalog, method: heleket, option: option("USDT:OTHER"), amount: 100 }),
    null,
  );
  assert.equal(
    planTopupDispatch({
      catalog: [method("heleket", "crypto", [])],
      method: method("heleket", "crypto", []),
      option: option("USDT"),
      amount: 100,
    }),
    null,
  );
});

test("purchase and gift dispatch plans preserve flags and exclude stars from gifts", () => {
  const catalog = Object.entries(SUPPORT_MATRIX).flatMap(([provider, keys]) =>
    keys.map((methodKey) => provider === "heleket"
      ? helekMethod()
      : method(provider as PaymentMethodProvider, methodKey)),
  );
  const expectedProviderBody = (provider: Exclude<PaymentMethodProvider, "stars">, methodKey: string, isGift: boolean) => {
    const base = { plan_id: 10, period_id: 20, device_addon_quantity: 2, is_gift: isGift };
    if (provider === "heleket") return { ...base, currency: "USDT" };
    if (provider === "platega") return { ...base, method_id: PLATEGA_METHOD_IDS[methodKey] };
    if (provider === "moxin") return { ...base, method_key: methodKey };
    if (provider === "2328pay") return base;
    return { ...base, payment_method: methodKey };
  };
  for (const provider of Object.keys(SUPPORT_MATRIX) as PaymentMethodProvider[]) {
    for (const methodKey of SUPPORT_MATRIX[provider]) {
      const selected = catalog.find((item) => item.provider === provider && item.method_key === methodKey)!;
      const purchase = planPurchaseDispatch({
        catalog,
        method: selected,
        option: provider === "heleket" ? selected.options[1] : null,
        planId: 10,
        periodId: 20,
        addonQuantity: provider === "stars" ? 0 : 2,
        isGift: false,
      });
      if (provider === "stars") {
        assert.deepEqual(purchase, { kind: "stars", provider: "stars", route: null, body: null });
        assert.equal(planPurchaseDispatch({
          catalog,
          method: selected,
          option: null,
          planId: 10,
          periodId: 20,
          addonQuantity: 1,
          isGift: false,
        }), null);
        assert.equal(planPurchaseDispatch({
          catalog,
          method: selected,
          option: null,
          planId: 10,
          periodId: 20,
          addonQuantity: 0,
          carriedAddonQuantity: 1,
          isGift: false,
        }), null);
        const gift = planPurchaseDispatch({
          catalog,
          method: selected,
          option: null,
          planId: 10,
          periodId: 20,
          addonQuantity: 0,
          isGift: true,
        });
        assert.equal(gift, null);
        continue;
      }
      assert.ok(purchase && purchase.kind === "invoice", `${provider}/${methodKey}`);
      assert.equal(purchase.route, `/api/cabinet/subscription/purchase/${provider}`);
      assert.deepEqual(purchase.body, expectedProviderBody(provider, methodKey, false));

      const gift = planPurchaseDispatch({
        catalog,
        method: selected,
        option: provider === "heleket" ? selected.options[1] : null,
        planId: 10,
        periodId: 20,
        addonQuantity: 2,
        isGift: true,
      });
      assert.ok(gift && gift.kind === "invoice", `gift ${provider}/${methodKey}`);
      assert.equal(gift.route, `/api/cabinet/subscription/purchase/${provider}`);
      assert.deepEqual(gift.body, expectedProviderBody(provider, methodKey, true));
      assert.equal((gift.body as { is_gift: unknown }).is_gift, true);
    }
  }

  const catalogOnlyMoxin = [method("moxin", "sbp")];
  const stalePlatega = method("platega", "sbp");
  assert.equal(
    planPurchaseDispatch({
      catalog: catalogOnlyMoxin,
      method: stalePlatega,
      option: null,
      planId: 10,
      periodId: 20,
      addonQuantity: 0,
      isGift: false,
    }),
    null,
  );
  assert.equal(
    planPurchaseDispatch({
      catalog: [method("platega", "sbp")],
      method: method("platega", "ru_card"),
      option: null,
      planId: 10,
      periodId: 20,
      addonQuantity: 0,
      isGift: false,
    }),
    null,
  );
  assert.equal(
    planPurchaseDispatch({
      catalog,
      method: catalog.find((item) => item.provider === "rollypay" && item.method_key === "sbp")!,
      option: null,
      planId: 0,
      periodId: 20,
      addonQuantity: 0,
      isGift: false,
    }),
    null,
  );
  assert.equal(
    planPurchaseDispatch({
      catalog,
      method: catalog.find((item) => item.provider === "rollypay" && item.method_key === "sbp")!,
      option: null,
      planId: 10,
      periodId: 20,
      addonQuantity: 0,
      isGift: "yes",
    }),
    null,
  );
});

test("shortfall dispatch plans support only hosted providers and never default Heleket currency", () => {
  const catalog = Object.entries(SUPPORT_MATRIX).flatMap(([provider, keys]) =>
    keys.map((methodKey) => provider === "heleket"
      ? helekMethod()
      : method(provider as PaymentMethodProvider, methodKey)),
  );
  for (const provider of Object.keys(SUPPORT_MATRIX) as PaymentMethodProvider[]) {
    for (const methodKey of SUPPORT_MATRIX[provider]) {
      const selected = catalog.find((item) => item.provider === provider && item.method_key === methodKey)!;
      const plan = planShortfallDispatch({
        catalog,
        method: selected,
        option: provider === "heleket" ? selected.options[0] : null,
        planId: 10,
        periodId: 20,
        addonQuantity: 1,
        isGift: true,
      });
      if (provider === "stars") {
        assert.equal(plan, null, "stars must not route to shortfall");
        continue;
      }
      assert.ok(plan && plan.kind === "invoice", `${provider}/${methodKey}`);
      assert.equal(plan.route, "/api/cabinet/subscription/purchase/topup-shortfall");
      const expected: Record<string, unknown> = {
        plan_id: 10,
        period_id: 20,
        payment_method: methodKey,
        payment_provider: provider,
        device_addon_quantity: 1,
        is_gift: true,
      };
      if (provider === "heleket") expected.payment_currency = "USDT";
      assert.deepEqual(plan.body, expected);
    }
  }
  const heleket = helekMethod();
  assert.equal(
    planShortfallDispatch({
      catalog: [heleket],
      method: heleket,
      option: null,
      planId: 10,
      periodId: 20,
      addonQuantity: 0,
      isGift: false,
    }),
    null,
  );
  const plategaCatalog = [method("platega", "sbp")];
  const stale = method("platega", "crypto");
  assert.equal(
    planShortfallDispatch({
      catalog: plategaCatalog,
      method: stale,
      option: null,
      planId: 10,
      periodId: 20,
      addonQuantity: 0,
      isGift: false,
    }),
    null,
  );
  assert.equal(
    planShortfallDispatch({
      catalog: [method("rollypay", "card_mir")],
      method: method("rollypay", "card"),
      option: null,
      planId: 10,
      periodId: 20,
      addonQuantity: 0,
      isGift: false,
    }),
    null,
  );
});

test("response provider mismatch is rejected when a provider field or shortfall result is present", () => {
  assert.equal(paymentResponseMatchesProvider({ provider: "rollypay", payment_id: 1 }, "rollypay"), true);
  assert.equal(paymentResponseMatchesProvider({ provider: "platega", payment_id: 1 }, "rollypay"), false);
  assert.equal(paymentResponseMatchesProvider({ provider: null }, "platega"), false);
  assert.equal(paymentResponseMatchesProvider({ provider: 2 }, "platega"), false);
  assert.equal(paymentResponseMatchesProvider({ payment_id: 1 }, "platega"), true);
  assert.equal(
    paymentResponseMatchesProvider({ payment_id: 1 }, "platega", { requireProvider: true }),
    false,
  );
  assert.equal(
    paymentResponseMatchesProvider({ provider: "platega", payment_id: 1 }, "platega", { requireProvider: true }),
    true,
  );
  assert.equal(paymentResponseMatchesProvider(null, "platega"), false);
  assert.equal(paymentResponseMatchesProvider("response", "platega"), false);
  assert.equal(paymentResponseMatchesProvider([], "platega"), false);
});
