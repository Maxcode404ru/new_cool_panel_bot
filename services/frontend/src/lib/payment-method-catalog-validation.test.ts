import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { url: string; init: RequestInit }[],
  response: null as Response | null,
};
Reflect.set(globalThis, "__paymentCatalogValidationHarness", harness);
const clientUrl = new URL("./api/client.ts", import.meta.url).href;

registerHooks({
  load(url, context, nextLoad) {
    if (url === clientUrl) {
      return {
        format: "module",
        source: stripTypeScriptTypes(readFileSync(new URL(url), "utf8"), { mode: "transform" }),
        shortCircuit: true,
      };
    }
    return nextLoad(url, context);
  },
  resolve(specifier, context, nextResolve) {
    if (specifier === "next/headers") {
      const source = `export async function headers() { return new Headers(); }
        export async function cookies() { return { get() { return undefined; } }; }`;
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    if (specifier === "./backend-request" && context.parentURL === clientUrl) {
      const source = `export async function requestBackend(url, init) {
        const h = globalThis.__paymentCatalogValidationHarness;
        h.calls.push({ url, init });
        if (!h.response) throw new Error("Unexpected backend request");
        return h.response;
      }`;
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    if (specifier.startsWith("@/lib/")) {
      return { url: new URL(`./${specifier.slice(6)}.ts`, import.meta.url).href, shortCircuit: true };
    }
    if (specifier.startsWith(".") && context.parentURL?.startsWith("file:")) {
      const url = new URL(`${specifier}.ts`, context.parentURL);
      if (existsSync(url)) return { url: url.href, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

process.env.BACKEND_INTERNAL_URL = "https://backend.invalid";
const { fetchPublicPaymentMethods, fetchBalancePaymentMethods } = await import("./api/payment-methods.ts");
const { BackendError } = await import("./api/client.ts");

function fullMethod(provider: string, methodKey: string, options: unknown[] = []) {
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

function reset(payload: unknown = [], status = 200, rawBody?: string) {
  harness.calls = [];
  harness.response = rawBody !== undefined
    ? new Response(rawBody, { status, headers: { "Content-Type": "application/json" } })
    : Response.json(payload, { status });
}

test("catalog API fetch results keep existing valid fields and reject non-array JSON", async () => {
  const methods = [{
    provider: "stars",
    method_key: "stars",
    display_name: "Stars",
    display_name_ru: "Звёзды",
    display_name_en: "Stars",
    min_amount_rub: 100,
    markup_percent: "0",
    priority: 1,
    options: [],
  }];
  reset(methods);
  assert.deepEqual(await fetchPublicPaymentMethods(), methods);
  assert.equal(harness.calls.length, 1);

  for (const value of [null, undefined, {}, "methods", 42, true]) {
    reset(value);
    assert.deepEqual(await fetchPublicPaymentMethods(), [], JSON.stringify(value));
    assert.deepEqual(await fetchBalancePaymentMethods("token"), [], JSON.stringify(value));
  }
  reset(undefined, 200, "{");
  assert.deepEqual(await fetchPublicPaymentMethods(), []);
  assert.deepEqual(await fetchBalancePaymentMethods("token"), []);
});

test("catalog API runtime validation removes invalid provider/method pairs and malformed entries", async () => {
  const payload = [
    fullMethod("platega", "sbp", [{ option_key: "USDT", display_name: "USDT", min_amount_rub: 0 }]),
    fullMethod("platega", "ru_card"),
    fullMethod("platega", "toString"),
    fullMethod("rollypay", "card"),
    fullMethod("rollypay", "yoomoney"),
    fullMethod("moxin", "card_mir"),
    fullMethod("unknown", "sbp"),
    fullMethod("heleket", "sbp", [{ option_key: "USDT", display_name: "USDT" }]),
    fullMethod("heleket", "crypto", []),
    fullMethod("heleket", "crypto", [{ option_key: "BTC", display_name: "BTC" }]),
    fullMethod("heleket", "crypto", [
      { option_key: "BTC", display_name: "BTC" },
      { option_key: "USDT:TRC20", display_name: "USDT", min_amount_rub: 0 },
    ]),
    fullMethod("stars", "stars"),
    fullMethod("anore", "yoomoney"),
    fullMethod("moxin", "sbp"),
    null,
    1,
    "method",
    [],
    { provider: "platega", method_key: null },
    { provider: "anore", method_key: "sbp", display_name: 123 },
    { provider: "cispay", method_key: "sbp", options: "USDT" },
  ];
  reset(payload);
  const publicMethods = await fetchPublicPaymentMethods();
  assert.deepEqual(
    publicMethods.map((method) => `${method.provider}/${method.method_key}`),
    [
      "platega/sbp",
      "heleket/crypto",
      "stars/stars",
      "anore/yoomoney",
      "moxin/sbp",
    ],
  );
  assert.deepEqual(
    publicMethods.find((method) => method.provider === "heleket")?.options.map((option) => option.option_key),
    ["USDT:TRC20"],
  );

  reset(payload);
  const balanceMethods = await fetchBalancePaymentMethods("token");
  assert.deepEqual(
    balanceMethods.map((method) => `${method.provider}/${method.method_key}`),
    ["platega/sbp", "heleket/crypto", "stars/stars", "anore/yoomoney", "moxin/sbp"],
  );
  assert.equal(
    new Headers(harness.calls[0].init.headers).get("authorization"),
    "Bearer token",
  );
});

test("catalog API errors keep BackendError status behavior", async () => {
  reset({ detail: "maintenance_active" }, 503);
  await assert.rejects(fetchPublicPaymentMethods(), (error) => {
    assert.ok(error instanceof BackendError);
    assert.equal(error.status, 503);
    return true;
  });
  reset({ detail: "maintenance_active" }, 503);
  await assert.rejects(fetchBalancePaymentMethods("token"), (error) => {
    assert.ok(error instanceof BackendError);
    assert.equal(error.status, 503);
    return true;
  });
  assert.equal(harness.calls.length, 1);
});
