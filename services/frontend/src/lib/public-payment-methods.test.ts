import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { url: string; init: RequestInit }[],
  response: null as Response | null,
};
Reflect.set(globalThis, "__publicPaymentMethodsHarness", harness);
const clientUrl = new URL("./api/client.ts", import.meta.url).href;

registerHooks({
  load(url, context, nextLoad) {
    if (url === clientUrl) {
      return { format: "module", source: stripTypeScriptTypes(readFileSync(new URL(url), "utf8"), { mode: "transform" }), shortCircuit: true };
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
        const h = globalThis.__publicPaymentMethodsHarness;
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

function reset(status = 200, payload: unknown = methods) {
  harness.calls = [];
  harness.response = Response.json(payload, { status });
}

test("public payment methods use the stable unauthenticated backend alias", async () => {
  reset();
  assert.deepEqual(await fetchPublicPaymentMethods(), methods);
  assert.equal(harness.calls.length, 1);
  const [{ url, init }] = harness.calls;
  assert.equal(url, "https://backend.invalid/api/payment-methods");
  assert.equal(init.method, "GET");
  assert.equal(new Headers(init.headers).get("authorization"), null);
  assert.equal(init.cache, "no-store");
});

test("the cabinet balance list keeps its authenticated route", async () => {
  reset();
  assert.deepEqual(await fetchBalancePaymentMethods("token"), methods);
  assert.equal(harness.calls[0].url, "https://backend.invalid/api/me/balance/payment-methods");
  assert.equal(new Headers(harness.calls[0].init.headers).get("authorization"), "Bearer token");
});

test("public payment method failures keep the upstream status", async () => {
  reset(503, { detail: "maintenance_active" });
  await assert.rejects(fetchPublicPaymentMethods(), (error) => {
    assert.ok(error instanceof BackendError);
    assert.equal(error.status, 503);
    return true;
  });
});
