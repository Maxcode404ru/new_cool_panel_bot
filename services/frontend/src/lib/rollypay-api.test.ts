import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { url: string; method: string; body: unknown }[],
  responses: [] as Response[],
  denySession: false,
  permissions: [] as string[],
};
Reflect.set(globalThis, "__rollypayApiHarness", harness);

const apiUrl = (name: string) => new URL(`./api/${name}.ts`, import.meta.url).href;
const mocks: Record<string, string> = {
  "next/headers": `export async function headers() { return new Headers(); }
    export async function cookies() { return { get() { return undefined; } }; }`,
  "@/lib/route-guard": `import { NextResponse } from "next/server.js";
    export async function requireSession() {
      return globalThis.__rollypayApiHarness.denySession
        ? NextResponse.json({ error: "unauthorized" }, { status: 401 })
        : { token: "test-session", session: { permissions: globalThis.__rollypayApiHarness.permissions } };
    }`,
  "@/lib/api": `export * from ${JSON.stringify(apiUrl("rollypay"))};
    export { checkMePayment, checkAdminPayment } from ${JSON.stringify(apiUrl("payment-detail"))};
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
        const h = globalThis.__rollypayApiHarness;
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
const { topupBalanceRollyPay, purchaseRollyPay } = await import("./api/rollypay.ts");
const { ROLLYPAY_METHOD_KEYS } = await import("./rollypay-payment.ts");
const methods = await import("./api/admin-payment-methods.ts");
const providers = await import("./api/admin-payment-providers.ts");
const { fetchBalancePaymentMethods } = await import("./api/payment-methods.ts");
const { fetchBalanceHistory } = await import("./api/balance.ts");
const { fetchMePayment, checkMePayment, checkAdminPayment } = await import("./api/payment-detail.ts");
const { purchaseTopupShortfall } = await import("./api/purchase.ts");
const topupRoute = await import("../app/api/cabinet/balance/topup/rollypay/route.ts");
const purchaseRoute = await import("../app/api/cabinet/subscription/purchase/rollypay/route.ts");
const checkRoute = await import("../app/api/cabinet/payments/[paymentUuid]/check/route.ts");

function reset(payload: unknown, status = 200, headers: Record<string, string> = {}) {
  harness.calls = [];
  harness.responses = [Response.json(payload, { status, headers })];
  harness.denySession = false;
  harness.permissions = [];
}

function lastCall() {
  assert.equal(harness.calls.length, 1, "one backend request per action");
  return harness.calls[0];
}

const invoice = {
  payment_id: 41,
  payment_uuid: "f3a09efa-a32f-4b60-9e45-1fca71234db1",
  payment_url: "https://pay.rollypay.io/pay/tok_41",
  transaction_id: "pay_b5b773de-b7f4-4c20-93da-2ab5f8679ba5",
  order_id: "ttx_order_41",
  method_key: "sbp",
  rub_amount: "100.00",
  display_amount: "102.50",
  display_currency: "RUB",
  markup_percent: "2.50",
  recreate_after_seconds: 60,
  expires_at: "2026-12-16T16:00:00Z",
};

test("RollyPay balance and subscription checkout preserve every canonical method", async () => {
  for (const payment_method of ROLLYPAY_METHOD_KEYS) {
    const result = { ...invoice, method_key: payment_method };
    reset(result);
    assert.deepEqual(await topupBalanceRollyPay("token", { amount: "100.00", payment_method }), result);
    assert.equal(lastCall().url, "https://backend.invalid/api/me/balance/topup/rollypay");
    assert.deepEqual(lastCall().body, { amount: "100.00", payment_method });

    reset(result);
    assert.deepEqual(await purchaseRollyPay("token", { plan_id: 2, period_id: 3, payment_method, device_addon_quantity: 1 }), result);
    assert.equal(lastCall().url, "https://backend.invalid/api/me/subscription/purchase/rollypay");
    assert.deepEqual(lastCall().body, { plan_id: 2, period_id: 3, payment_method, device_addon_quantity: 1 });
  }
});

test("RollyPay provider settings keep credentials write-only and expose readiness", async () => {
  const settings = {
    provider: "rollypay", enabled: true, webhook_path: "/api/rollypay",
    api_key_configured: true, webhook_secret_configured: true, ready: true,
  };
  reset({ ...settings, api_key: "rpk_test_key", webhook_secret: "signing-secret" });
  const updated = await providers.updateAdminPaymentProvider("token", "rollypay", {
    api_key: "rpk_test_key", webhook_secret: "signing-secret", enabled: true,
  });
  assert.equal(lastCall().url, "https://backend.invalid/api/admin/payment-providers/rollypay");
  assert.equal(lastCall().method, "PATCH");
  assert.deepEqual(lastCall().body, {
    api_key: "rpk_test_key", webhook_secret: "signing-secret", enabled: true,
  });
  assert.deepEqual(updated, settings);

  reset(settings);
  assert.deepEqual(await providers.fetchAdminPaymentProvider("token", "rollypay"), settings);
  assert.equal(lastCall().url, "https://backend.invalid/api/admin/payment-providers/rollypay");
});

test("admin method catalog requests every RollyPay method pair", async () => {
  for (const method_key of ROLLYPAY_METHOD_KEYS) {
    reset({ provider: "rollypay", method_key, id: 4 });
    await methods.createAdminPaymentMethod("token", { provider: "rollypay", method_key, markup_percent: 2.5 });
    assert.equal((lastCall().body as { provider: string }).provider, "rollypay");
    assert.equal((lastCall().body as { method_key: string }).method_key, method_key);
    reset({ provider: "rollypay", method_key, id: 4 });
    await methods.updateAdminPaymentMethod("token", 4, { provider: "rollypay" });
    assert.deepEqual(lastCall().body, { provider: "rollypay" });
  }
});

test("payment methods, history, and status checks accept RollyPay", async () => {
  reset([{ provider: "rollypay", method_key: "card_mir", display_name: "CARD MIR" }]);
  assert.equal((await fetchBalancePaymentMethods("token"))[0].provider, "rollypay");
  reset({ items: [{ provider: "rollypay", status: "pending", payment_url: invoice.payment_url }] });
  assert.equal((await fetchBalanceHistory("token", 1, 10)).items[0].provider, "rollypay");
  reset({ provider: "rollypay", status: "pending", payment_url: invoice.payment_url });
  assert.equal((await fetchMePayment("token", invoice.payment_uuid)).provider, "rollypay");
  reset({ status: "completed" });
  assert.equal((await checkMePayment("token", invoice.payment_uuid)).status, "completed");
  assert.equal(lastCall().url, `https://backend.invalid/api/me/payments/${invoice.payment_uuid}/check`);
  reset({ status: "error", reason: "rollypay_payment_amount_mismatch" });
  const ownerCheck = await checkMePayment("token", invoice.payment_uuid);
  assert.equal(ownerCheck.status, "error");
  assert.equal(ownerCheck.reason, "rollypay_payment_amount_mismatch");
  reset({ status: "error", reason: "provider_check_failed" });
  const adminCheck = await checkAdminPayment("token", invoice.payment_uuid);
  assert.equal(adminCheck.status, "error");
  assert.equal(adminCheck.reason, "provider_check_failed");
  assert.equal(lastCall().url, `https://backend.invalid/api/admin/payments/${invoice.payment_uuid}/check`);
  reset({ status: "error", reason: null });
  assert.equal((await checkMePayment("token", invoice.payment_uuid)).reason, null);
});

test("payment check proxy forwards the reason for owner and admin checks", async () => {
  const request = new Request(`https://frontend.invalid/api/cabinet/payments/${invoice.payment_uuid}/check`, { method: "POST" });
  const params = { params: Promise.resolve({ paymentUuid: invoice.payment_uuid }) };

  reset({ status: "error", reason: "rollypay_payment_amount_mismatch" });
  const ownerResponse = await checkRoute.POST(request, params);
  assert.equal(ownerResponse.status, 200);
  assert.deepEqual(await ownerResponse.json(), { status: "error", reason: "rollypay_payment_amount_mismatch" });
  assert.equal(lastCall().url, `https://backend.invalid/api/me/payments/${invoice.payment_uuid}/check`);

  reset({ status: "error", reason: "provider_check_failed" });
  harness.permissions = ["admin"];
  const adminResponse = await checkRoute.POST(request, params);
  assert.equal(adminResponse.status, 200);
  assert.deepEqual(await adminResponse.json(), { status: "error", reason: "provider_check_failed" });
  assert.equal(lastCall().url, `https://backend.invalid/api/admin/payments/${invoice.payment_uuid}/check`);
});

test("shortfall preserves the selected RollyPay method", async () => {
  for (const payment_method of ROLLYPAY_METHOD_KEYS) {
    reset({ provider: "rollypay", payment_uuid: invoice.payment_uuid });
    const result = await purchaseTopupShortfall("token", {
      plan_id: 2, period_id: 3, payment_provider: "rollypay", payment_method,
    });
    assert.equal(result.provider, "rollypay");
    assert.deepEqual(lastCall().body, { plan_id: 2, period_id: 3, payment_provider: "rollypay", payment_method });
  }
});

test("RollyPay checkout routes preserve authorization, minimum errors, and cooldown", async () => {
  const topupRequest = (body: unknown) => new Request("https://frontend.invalid/api/cabinet/balance/topup/rollypay", {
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

  reset({ detail: "rollypay_configuration_error" }, 503);
  const purchase = await purchaseRoute.POST(new Request("https://frontend.invalid/api/cabinet/subscription/purchase/rollypay", {
    method: "POST", body: JSON.stringify({ plan_id: 2, period_id: 3, payment_method: "sbp" }),
  }));
  assert.equal(purchase.status, 503);
  assert.deepEqual(await purchase.json(), { error: "purchase_failed", detail: "rollypay_configuration_error" });
  lastCall();

  reset({ detail: "cooldown:42" }, 429, { "Retry-After": "42" });
  const cooldown = await purchaseRoute.POST(new Request("https://frontend.invalid/api/cabinet/subscription/purchase/rollypay", {
    method: "POST", body: JSON.stringify({ plan_id: 2, period_id: 3, payment_method: "crypto" }),
  }));
  assert.equal(cooldown.status, 429);
  assert.equal(cooldown.headers.get("retry-after"), "42");
  assert.deepEqual(await cooldown.json(), { error: "payment_cooldown", retry_after: 42 });
  lastCall();
});

test("RollyPay checkout routes canonicalize card aliases and reject unknown methods", async () => {
  const request = (method: string) => new Request("https://frontend.invalid/api/cabinet/balance/topup/rollypay", {
    method: "POST", body: JSON.stringify({ amount: "100.00", payment_method: method }),
  });
  for (const alias of ["card", "mir_card"]) {
    reset(invoice);
    assert.equal((await topupRoute.POST(request(alias))).status, 200);
    assert.deepEqual(lastCall().body, { amount: "100.00", payment_method: "card_mir" });
  }
  reset(null);
  assert.equal((await topupRoute.POST(request("yoomoney"))).status, 400);
  assert.equal(harness.calls.length, 0);
});

test("RollyPay checkout routes keep Turnstile challenges and filter unknown errors", async () => {
  const request = () => new Request("https://frontend.invalid/api/cabinet/balance/topup/rollypay", {
    method: "POST", body: JSON.stringify({ amount: "100.00", payment_method: "sbp" }),
  });
  const challenge = { detail: "turnstile_required", captcha_required: true, captcha_challenge: "signed-challenge" };
  reset(challenge, 403, { "Retry-After": "15" });
  const guarded = await topupRoute.POST(request());
  assert.equal(guarded.status, 403);
  assert.equal(guarded.headers.get("retry-after"), "15");
  assert.deepEqual(await guarded.json(), challenge);
  lastCall();

  for (const detail of ["rollypay_invalid_provider_response", "rollypay_provider_error"]) {
    reset({ detail }, 502);
    const failure = await topupRoute.POST(request());
    assert.equal(failure.status, 502);
    assert.deepEqual(await failure.json(), { error: "topup_failed" });
    lastCall();
  }
});
