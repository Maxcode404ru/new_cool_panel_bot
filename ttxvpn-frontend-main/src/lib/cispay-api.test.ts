import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { url: string; method: string; body: unknown }[],
  responses: [] as Response[],
  denySession: false,
};
Reflect.set(globalThis, "__cispayApiHarness", harness);

const apiUrl = (name: string) => new URL(`./api/${name}.ts`, import.meta.url).href;
const mocks: Record<string, string> = {
  "next/headers": `export async function headers() { return new Headers(); }
    export async function cookies() { return { get() { return undefined; } }; }`,
  "@/lib/route-guard": `import { NextResponse } from "next/server.js";
    export async function requireSession() {
      return globalThis.__cispayApiHarness.denySession
        ? NextResponse.json({ error: "unauthorized" }, { status: 401 })
        : { token: "test-session", session: { permissions: [] } };
    }`,
  "@/lib/api": `export * from ${JSON.stringify(apiUrl("cispay"))};
    export { BackendError } from ${JSON.stringify(apiUrl("client"))};`,
};

registerHooks({
  load(url, context, nextLoad) {
    if (url === apiUrl("client")) {
      return { format: "module", source: stripTypeScriptTypes(readFileSync(new URL(url), "utf8"), { mode: "transform" }), shortCircuit: true };
    }
    return nextLoad(url, context);
  },
  resolve(specifier, context, nextResolve) {
    if (mocks[specifier]) return { url: `data:text/javascript,${encodeURIComponent(mocks[specifier])}`, shortCircuit: true };
    if (specifier === "./backend-request" && context.parentURL === apiUrl("client")) {
      const source = `export async function requestBackend(url, init) {
        const h = globalThis.__cispayApiHarness;
        h.calls.push({ url, method: init.method, body: typeof init.body === "string" ? JSON.parse(init.body) : null });
        const response = h.responses.shift();
        if (!response) throw new Error("Unexpected backend request");
        return response;
      }`;
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    if (specifier === "next/server" || specifier === "next/server.js") {
      return nextResolve("next/server.js", { ...context, parentURL: import.meta.url });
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
const { topupBalanceCisPay, purchaseCisPay } = await import("./api/cispay.ts");
const { CISPAY_METHOD_KEYS } = await import("./cispay-payment.ts");
const methods = await import("./api/admin-payment-methods.ts");
const providers = await import("./api/admin-payment-providers.ts");
const { fetchBalancePaymentMethods } = await import("./api/payment-methods.ts");
const { fetchBalanceHistory } = await import("./api/balance.ts");
const { fetchMePayment, checkMePayment } = await import("./api/payment-detail.ts");
const { purchaseTopupShortfall } = await import("./api/purchase.ts");
const topupRoute = await import("../app/api/cabinet/balance/topup/cispay/route.ts");
const purchaseRoute = await import("../app/api/cabinet/subscription/purchase/cispay/route.ts");

function reset(payload: unknown, status = 200, headers: Record<string, string> = {}) {
  harness.calls = [];
  harness.responses = [Response.json(payload, { status, headers })];
  harness.denySession = false;
}

function lastCall() {
  assert.equal(harness.calls.length, 1, "one backend request per action");
  return harness.calls[0];
}

const invoice = {
  payment_id: 31,
  payment_uuid: "f3a09efa-a32f-4b60-9e45-1fca71234db1",
  payment_url: "https://checkout.example/cispay/31",
  transaction_id: "transaction-31",
  order_id: "order-31",
  method_key: "sbp",
  rub_amount: "100.00",
  display_amount: "105.00",
  display_currency: "RUB",
  markup_percent: "5.00",
  recreate_after_seconds: 30,
};

test("cisPay balance and subscription checkout preserve every canonical method and its display currency", async () => {
  for (const payment_method of CISPAY_METHOD_KEYS) {
    const result = payment_method === "crypto"
      ? { ...invoice, method_key: payment_method, display_amount: "5.25", display_currency: "USD" }
      : { ...invoice, method_key: payment_method };
    reset(result);
    assert.deepEqual(await topupBalanceCisPay("token", { amount: "100.00", payment_method }), result);
    assert.equal(lastCall().url, "https://backend.invalid/api/me/balance/topup/cispay");
    assert.deepEqual(lastCall().body, { amount: "100.00", payment_method });

    reset(result);
    assert.deepEqual(await purchaseCisPay("token", { plan_id: 2, period_id: 3, payment_method, device_addon_quantity: 1 }), result);
    assert.equal(lastCall().url, "https://backend.invalid/api/me/subscription/purchase/cispay");
    assert.deepEqual(lastCall().body, { plan_id: 2, period_id: 3, payment_method, device_addon_quantity: 1 });
  }
});

test("cisPay provider settings keep credentials write-only and expose readback flags", async () => {
  const settings = {
    provider: "cispay", enabled: true, webhook_path: "/api/cispay",
    merchant_id_configured: true, api_key_configured: true, ready: true,
  };
  reset({ ...settings, merchant_id: "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6", api_key: "cis_sec_test" });
  const updated = await providers.updateAdminPaymentProvider("token", "cispay", {
    merchant_id: "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6", api_key: "cis_sec_test", enabled: true,
  });
  assert.equal(lastCall().url, "https://backend.invalid/api/admin/payment-providers/cispay");
  assert.equal(lastCall().method, "PATCH");
  assert.deepEqual(lastCall().body, { merchant_id: "7b3eeea4-9ca6-4a64-a7b4-19c16939a1c6", api_key: "cis_sec_test", enabled: true });
  assert.deepEqual(updated, settings);

  reset(settings);
  assert.deepEqual(await providers.fetchAdminPaymentProvider("token", "cispay"), settings);
  assert.equal(lastCall().url, "https://backend.invalid/api/admin/payment-providers/cispay");
});

test("admin method catalog requests every cisPay method pair", async () => {
  for (const method_key of CISPAY_METHOD_KEYS) {
    reset({ provider: "cispay", method_key, id: 4 });
    await methods.createAdminPaymentMethod("token", { provider: "cispay", method_key, min_amount_rub: 50, markup_percent: 0 });
    assert.equal((lastCall().body as { provider: string }).provider, "cispay");
    assert.equal((lastCall().body as { method_key: string }).method_key, method_key);
    reset({ provider: "cispay", method_key, id: 4 });
    await methods.updateAdminPaymentMethod("token", 4, { provider: "cispay" });
    assert.deepEqual(lastCall().body, { provider: "cispay" });
  }
});

test("payment methods, history, and status checks accept cisPay", async () => {
  reset([{ provider: "cispay", method_key: "card_mir", display_name: "CARD MIR" }]);
  assert.equal((await fetchBalancePaymentMethods("token"))[0].provider, "cispay");
  reset({ items: [{ provider: "cispay", status: "pending", payment_url: invoice.payment_url }] });
  assert.equal((await fetchBalanceHistory("token", 1, 10)).items[0].provider, "cispay");
  reset({ provider: "cispay", status: "pending", payment_url: invoice.payment_url });
  assert.equal((await fetchMePayment("token", invoice.payment_uuid)).provider, "cispay");
  reset({ status: "completed" });
  assert.equal((await checkMePayment("token", invoice.payment_uuid)).status, "completed");
  assert.equal(lastCall().url, `https://backend.invalid/api/me/payments/${invoice.payment_uuid}/check`);
});

test("shortfall preserves the selected cisPay method", async () => {
  for (const payment_method of CISPAY_METHOD_KEYS) {
    reset({ provider: "cispay", payment_uuid: invoice.payment_uuid });
    const result = await purchaseTopupShortfall("token", {
      plan_id: 2, payment_provider: "cispay", payment_method,
    });
    assert.equal(result.provider, "cispay");
    assert.deepEqual(lastCall().body, { plan_id: 2, payment_provider: "cispay", payment_method });
  }
});

test("cisPay checkout routes preserve authorization, minimum errors, and cooldown", async () => {
  const topupRequest = (body: unknown) => new Request("https://frontend.invalid/api/cabinet/balance/topup/cispay", {
    method: "POST", body: JSON.stringify(body),
  });
  reset(null);
  harness.denySession = true;
  assert.equal((await topupRoute.POST(topupRequest({ amount: "100.00", payment_method: "sbp" }))).status, 401);
  assert.equal(harness.calls.length, 0);

  reset({ detail: "payment_amount_below_minimum" }, 400);
  const minimum = await topupRoute.POST(topupRequest({ amount: "10.00", payment_method: "card_mir" }));
  assert.equal(minimum.status, 400);
  assert.deepEqual(await minimum.json(), { error: "topup_failed", detail: "payment_amount_below_minimum" });
  lastCall();

  reset({ detail: "cooldown:42" }, 429, { "Retry-After": "42" });
  const cooldown = await purchaseRoute.POST(new Request("https://frontend.invalid/api/cabinet/subscription/purchase/cispay", {
    method: "POST", body: JSON.stringify({ plan_id: 2, period_id: 3, payment_method: "sbp" }),
  }));
  assert.equal(cooldown.status, 429);
  assert.equal(cooldown.headers.get("retry-after"), "42");
  assert.deepEqual(await cooldown.json(), { error: "payment_cooldown", retry_after: 42 });
  lastCall();
});

test("cisPay checkout routes keep Turnstile challenges and filter unknown errors", async () => {
  const request = () => new Request("https://frontend.invalid/api/cabinet/balance/topup/cispay", {
    method: "POST", body: JSON.stringify({ amount: "100.00", payment_method: "sbp" }),
  });
  const challenge = { detail: "turnstile_required", captcha_required: true, captcha_challenge: "signed-challenge" };
  reset(challenge, 403, { "Retry-After": "15" });
  const guarded = await topupRoute.POST(request());
  assert.equal(guarded.status, 403);
  assert.equal(guarded.headers.get("retry-after"), "15");
  assert.deepEqual(await guarded.json(), challenge);
  lastCall();

  reset({ detail: "cispay_invalid_provider_response" }, 502);
  const failure = await topupRoute.POST(request());
  assert.equal(failure.status, 502);
  assert.deepEqual(await failure.json(), { error: "topup_failed" });
  lastCall();
});
