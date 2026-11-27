import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { url: string; method: string; body: unknown }[],
  responses: [] as Response[],
  denySession: false,
};
Reflect.set(globalThis, "__moxinApiHarness", harness);

const apiUrl = (name: string) => new URL(`./api/${name}.ts`, import.meta.url).href;
const mocks: Record<string, string> = {
  "next/headers": `export async function headers() { return new Headers(); }
    export async function cookies() { return { get() { return undefined; } }; }`,
  "@/lib/route-guard": `import { NextResponse } from "next/server.js";
    export async function requireSession() {
      return globalThis.__moxinApiHarness.denySession
        ? NextResponse.json({ error: "unauthorized" }, { status: 401 })
        : { token: "test-session", session: { permissions: [] } };
    }`,
  "@/lib/api": `export * from ${JSON.stringify(apiUrl("moxin"))};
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
        const h = globalThis.__moxinApiHarness;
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
const { topupBalanceMoxin, purchaseMoxin } = await import("./api/moxin.ts");
const methods = await import("./api/admin-payment-methods.ts");
const providers = await import("./api/admin-payment-providers.ts");
const { fetchBalancePaymentMethods } = await import("./api/payment-methods.ts");
const { fetchBalanceHistory } = await import("./api/balance.ts");
const { purchaseTopupShortfall, checkPayment } = await import("./api/purchase.ts");
const topupRoute = await import("../app/api/cabinet/balance/topup/moxin/route.ts");
const purchaseRoute = await import("../app/api/cabinet/subscription/purchase/moxin/route.ts");

function reset(payload: unknown, status = 200, headers: Record<string, string> = {}) {
  harness.calls = [];
  harness.responses = [Response.json(payload, { status, headers })];
  harness.denySession = false;
}

function lastCall() {
  assert.equal(harness.calls.length, 1, "one request, including mutation failure paths");
  return harness.calls[0];
}

test("Moxin checkout calls the backend moxin paths once and returns the invoice unchanged", async () => {
  const invoice = { provider: "moxin", payment_uuid: "f3a09efa-a32f-4b60-9e45-1fca71234db1", payment_url: "https://checkout.example/moxin/1" };
  reset(invoice);
  assert.deepEqual(await topupBalanceMoxin("token", { amount: "100.00", method_key: "sbp" }), invoice);
  assert.equal(lastCall().url, "https://backend.invalid/api/me/balance/topup/moxin");
  assert.deepEqual(lastCall().body, { amount: "100.00", method_key: "sbp" });
  reset(invoice);
  assert.equal((await purchaseMoxin("token", { plan_id: 2, period_id: 3, method_key: "crypto" })).payment_uuid, invoice.payment_uuid);
  assert.equal(lastCall().url, "https://backend.invalid/api/me/subscription/purchase/moxin");
  assert.deepEqual(lastCall().body, { plan_id: 2, period_id: 3, method_key: "crypto" });
});

test("admin methods and provider settings send the moxin ID unchanged", async () => {
  reset({ provider: "moxin", webhook_path: "/api/moxin" });
  const configured = await providers.updateAdminPaymentProvider("token", "moxin", { enabled: true });
  assert.equal(lastCall().url, "https://backend.invalid/api/admin/payment-providers/moxin");
  assert.equal(lastCall().method, "PATCH");
  assert.equal(configured.provider, "moxin");
  assert.equal(configured.webhook_path, "/api/moxin");
  reset({ provider: "moxin", webhook_path: "/api/moxin" });
  assert.equal((await providers.fetchAdminPaymentProvider("token", "moxin")).provider, "moxin");
  assert.equal(lastCall().url, "https://backend.invalid/api/admin/payment-providers/moxin");
  reset({ provider: "moxin", id: 1 });
  await methods.createAdminPaymentMethod("token", { provider: "moxin", method_key: "sbp", min_amount_rub: 1, markup_percent: 0 });
  assert.equal((lastCall().body as { provider: string }).provider, "moxin");
  reset({ provider: "moxin", id: 1 });
  assert.equal((await methods.updateAdminPaymentMethod("token", 1, { provider: "moxin" })).provider, "moxin");
  assert.deepEqual(lastCall().body, { provider: "moxin" });
});

test("public methods and persisted history read the moxin provider", async () => {
  reset([{ provider: "moxin", method_key: "sbp" }]);
  assert.equal((await fetchBalancePaymentMethods("token"))[0].provider, "moxin");
  reset({ items: [{ provider: "moxin", status: "pending", payment_url: "https://checkout.example/1" }] });
  assert.equal((await fetchBalanceHistory("token", 1, 10)).items[0].provider, "moxin");
});

test("shortfall and provider checks send the selected moxin provider", async () => {
  reset({ provider: "moxin", payment_uuid: "uuid" });
  const result = await purchaseTopupShortfall("token", { plan_id: 2, payment_provider: "moxin", payment_method: "sbp" });
  assert.equal(result.provider, "moxin");
  assert.deepEqual(lastCall().body, { plan_id: 2, payment_provider: "moxin", payment_method: "sbp" });
  reset({ status: "pending" });
  await checkPayment("token", "moxin", 1);
  assert.equal(lastCall().url, "https://backend.invalid/api/me/subscription/payment/moxin/1/check");
});

test("Moxin frontend routes preserve authorization, error filtering and cooldown headers", async () => {
  reset({ provider: "moxin" });
  harness.denySession = true;
  assert.equal((await topupRoute.POST(new Request("https://frontend.invalid/api/cabinet/balance/topup/moxin", { method: "POST" }))).status, 401);
  assert.equal(harness.calls.length, 0);
  reset({ detail: "moxin_not_configured" }, 503);
  const response = await topupRoute.POST(new Request("https://frontend.invalid/api/cabinet/balance/topup/moxin", { method: "POST", body: JSON.stringify({ amount: "100.00", method_key: "sbp" }) }));
  assert.equal(response.status, 503);
  assert.equal((await response.json()).detail, "moxin_not_configured");
  lastCall();
  reset({ detail: "cooldown:42" }, 429, { "Retry-After": "42" });
  const cooldown = await purchaseRoute.POST(new Request("https://frontend.invalid/api/cabinet/subscription/purchase/moxin", { method: "POST", body: JSON.stringify({ plan_id: 2, period_id: 3, method_key: "crypto" }) }));
  assert.equal(cooldown.status, 429);
  assert.equal(cooldown.headers.get("retry-after"), "42");
  lastCall();
});

test("Moxin checkout preserves Turnstile and hides unknown or legacy backend error details", async () => {
  const request = () => new Request("https://frontend.invalid/api/cabinet/balance/topup/moxin", {
    method: "POST", body: JSON.stringify({ amount: "100.00", method_key: "sbp" }),
  });
  const challenge = { detail: "turnstile_required", captcha_required: true, captcha_challenge: "signed-challenge" };
  reset(challenge, 403, { "Retry-After": "15" });
  const guarded = await topupRoute.POST(request());
  assert.equal(guarded.status, 403);
  assert.equal(guarded.headers.get("retry-after"), "15");
  assert.deepEqual(await guarded.json(), challenge);
  lastCall();
  for (const detail of ["moxin_invalid_provider_response", "datagio_not_configured"]) {
    reset({ detail }, 502);
    const failure = await topupRoute.POST(request());
    assert.equal(failure.status, 502);
    assert.deepEqual(await failure.json(), { error: "topup_failed" });
    lastCall();
  }
});
