import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { fn: string; token: string; input: unknown }[],
  responses: [] as (
    | { payload: unknown }
    | { error: { status: number; detail?: unknown; retryAfterSeconds?: number | null } }
  )[],
  denySession: false,
};
Reflect.set(globalThis, "__paymentBffHarness", harness);

const apiUrl = (name: string) => new URL(`./api/${name}.ts`, import.meta.url).href;
const mocks: Record<string, string> = {
  "next/headers": `export async function headers() { return new Headers(); }
    export async function cookies() { return { get() { return undefined; } }; }`,
  "@/lib/route-guard": `import { NextResponse } from "next/server.js";
    export async function requireSession() {
      return globalThis.__paymentBffHarness.denySession
        ? NextResponse.json({ error: "unauthorized" }, { status: 401 })
        : { token: "test-session", session: { permissions: [] } };
    }`,
  "@/lib/api": `import { BackendError } from ${JSON.stringify(apiUrl("client"))};
    export { BackendError };
    function record(fn, token, input) {
      const h = globalThis.__paymentBffHarness;
      h.calls.push({ fn, token, input });
      const next = h.responses.shift();
      if (!next) throw new Error("Unexpected backend request");
      if (next.error) throw new BackendError(next.error.status, "backend error", next.error.detail, next.error.retryAfterSeconds ?? null);
      return next.payload;
    }
    export async function topupBalanceHeleket(token, input) { return record("topupBalanceHeleket", token, input); }
    export async function purchaseHeleket(token, input) { return record("purchaseHeleket", token, input); }
    export async function topupBalancePlatega(token, input) { return record("topupBalancePlatega", token, input); }
    export async function purchasePlatega(token, input) { return record("purchasePlatega", token, input); }
    export async function topupBalanceRollyPay(token, input) { return record("topupBalanceRollyPay", token, input); }
    export async function purchaseRollyPay(token, input) { return record("purchaseRollyPay", token, input); }
    export async function purchaseTopupShortfall(token, input) { return record("purchaseTopupShortfall", token, input); }`,
};

registerHooks({
  load(url, context, nextLoad) {
    if (url === apiUrl("client")) {
      return {
        format: "module",
        source: stripTypeScriptTypes(readFileSync(new URL(url), "utf8"), { mode: "transform" }),
        shortCircuit: true,
      };
    }
    return nextLoad(url, context);
  },
  resolve(specifier, context, nextResolve) {
    if (mocks[specifier]) return { url: `data:text/javascript,${encodeURIComponent(mocks[specifier])}`, shortCircuit: true };
    if (specifier === "./backend-request" && context.parentURL === apiUrl("client")) {
      const source = `export async function requestBackend(url, init) {
        throw new Error("Unexpected backend transport request");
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
const topupHeleketRoute = await import("../app/api/cabinet/balance/topup/heleket/route.ts");
const purchaseHeleketRoute = await import("../app/api/cabinet/subscription/purchase/heleket/route.ts");
const topupPlategaRoute = await import("../app/api/cabinet/balance/topup/platega/route.ts");
const purchasePlategaRoute = await import("../app/api/cabinet/subscription/purchase/platega/route.ts");
const topupRollyPayRoute = await import("../app/api/cabinet/balance/topup/rollypay/route.ts");
const purchaseRollyPayRoute = await import("../app/api/cabinet/subscription/purchase/rollypay/route.ts");
const shortfallRoute = await import("../app/api/cabinet/subscription/purchase/topup-shortfall/route.ts");

function reset() {
  harness.calls = [];
  harness.responses = [];
  harness.denySession = false;
}

function queuePayload(payload: unknown) {
  harness.responses.push({ payload });
}

function queueError(status: number, detail?: unknown, retryAfterSeconds: number | null = null) {
  harness.responses.push({ error: { status, detail, retryAfterSeconds } });
}

function post(path: string, body: unknown) {
  return new Request(`https://frontend.invalid${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

function assertInvalid(result: Response) {
  assert.equal(result.status, 400);
  assert.deepEqual(harness.calls.length, 0);
}

test("payment BFF routes reject unauthenticated requests before parsing or upstream calls", async () => {
  const cases: [typeof topupHeleketRoute.POST, string, unknown][] = [
    [topupHeleketRoute.POST, "/api/cabinet/balance/topup/heleket", { amount: 100, currency: "USDT" }],
    [purchaseHeleketRoute.POST, "/api/cabinet/subscription/purchase/heleket", { plan_id: 1, period_id: 2, currency: "USDT" }],
    [topupPlategaRoute.POST, "/api/cabinet/balance/topup/platega", { amount: 100, method_id: 2 }],
    [purchasePlategaRoute.POST, "/api/cabinet/subscription/purchase/platega", { plan_id: 1, period_id: 2, method_id: 2 }],
    [shortfallRoute.POST, "/api/cabinet/subscription/purchase/topup-shortfall", {
      plan_id: 1, period_id: 2, payment_provider: "platega", payment_method: "crypto",
    }],
  ];
  for (const [handler, path, body] of cases) {
    reset();
    harness.denySession = true;
    const response = await handler(post(path, body));
    assert.equal(response.status, 401);
    assert.equal(harness.calls.length, 0, path);
  }
});

test("Platega top-up route requires a valid method_id and amount before upstream", async () => {
  const path = "/api/cabinet/balance/topup/platega";
  const invalid = [
    "{", null, [], {},
    { amount: 100 },
    { amount: "100", method_id: 2 },
    { amount: 0, method_id: 2 },
    { amount: -1, method_id: 2 },
    { amount: null, method_id: 2 },
    { amount: 100, method_id: null },
    { amount: 100, method_id: "2" },
    { amount: 100, method_id: 0 },
    { amount: 100, method_id: 1 },
    { amount: 100, method_id: 3 },
    { amount: 100, method_id: 12 },
    { amount: 100, method_id: 99 },
    { amount: 100, method_id: 2.5 },
    { amount: 100, method_id: true },
    { amount: 100, method_id: {} },
  ];
  for (const body of invalid) {
    reset();
    assertInvalid(await topupPlategaRoute.POST(post(path, body)));
  }
  for (const method_id of [2, 11, 13]) {
    reset();
    const invoice = { provider: "platega", method_id };
    queuePayload(invoice);
    const response = await topupPlategaRoute.POST(post(path, { amount: 150.5, method_id }));
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), invoice);
    assert.equal(harness.calls.length, 1);
    assert.deepEqual(harness.calls[0], {
      fn: "topupBalancePlatega",
      token: "test-session",
      input: { amount: 150.5, method_id },
    });
  }
});

test("Platega purchase route requires exact method ids and valid checkout fields", async () => {
  const path = "/api/cabinet/subscription/purchase/platega";
  const invalid = [
    "{", null, [], {},
    { plan_id: 1, period_id: 2 },
    { plan_id: 1, period_id: 2, method_id: 3 },
    { plan_id: 1, period_id: 2, method_id: 12 },
    { plan_id: 1, period_id: 2, method_id: "2" },
    { plan_id: 1, period_id: 2, method_id: null },
    { plan_id: 0, period_id: 2, method_id: 2 },
    { plan_id: 1, period_id: "2", method_id: 2 },
    { plan_id: 1, period_id: 2, method_id: 2, device_addon_quantity: -1 },
    { plan_id: 1, period_id: 2, method_id: 2, device_addon_quantity: 0.5 },
    { plan_id: 1, period_id: 2, method_id: 2, is_gift: "yes" },
  ];
  for (const body of invalid) {
    reset();
    assertInvalid(await purchasePlategaRoute.POST(post(path, body)));
  }
  for (const method_id of [2, 11, 13]) {
    reset();
    const input = { plan_id: 5, period_id: 6, method_id, device_addon_quantity: 2, is_gift: true };
    const invoice = { provider: "platega", method_id };
    queuePayload(invoice);
    const response = await purchasePlategaRoute.POST(post(path, input));
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), invoice);
    assert.equal(harness.calls.length, 1);
    assert.deepEqual(harness.calls[0], { fn: "purchasePlatega", token: "test-session", input });
  }
});

test("Heleket top-up route requires an explicit USDT currency and positive amount", async () => {
  const path = "/api/cabinet/balance/topup/heleket";
  const invalid = [
    "{", null, [], {},
    { amount: 100 },
    { amount: 100, currency: null },
    { amount: 100, currency: "" },
    { amount: 100, currency: "  " },
    { amount: 100, currency: "BTC" },
    { amount: 100, currency: 1 },
    { amount: 100, currency: {} },
    { amount: "100", currency: "USDT" },
    { amount: 0, currency: "USDT" },
    { amount: -1, currency: "USDT" },
  ];
  for (const body of invalid) {
    reset();
    assertInvalid(await topupHeleketRoute.POST(post(path, body)));
  }
  for (const currency of ["USDT", "USDT:TRC20"]) {
    reset();
    const invoice = { provider: "heleket", currency };
    queuePayload(invoice);
    const response = await topupHeleketRoute.POST(post(path, { amount: 150.5, currency }));
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), invoice);
    assert.equal(harness.calls.length, 1);
    assert.deepEqual(harness.calls[0], {
      fn: "topupBalanceHeleket",
      token: "test-session",
      input: { amount: 150.5, currency },
    });
  }
});

test("Heleket purchase route requires currency and preserves gift flags", async () => {
  const path = "/api/cabinet/subscription/purchase/heleket";
  const invalid = [
    "{", null, [], {},
    { plan_id: 1, period_id: 2 },
    { plan_id: 1, period_id: 2, currency: "" },
    { plan_id: 1, period_id: 2, currency: "BTC" },
    { plan_id: 1, period_id: 2, currency: null },
    { plan_id: 1, period_id: 2, currency: "USDT", device_addon_quantity: -1 },
    { plan_id: 1, period_id: 2, currency: "USDT", is_gift: "yes" },
    { plan_id: "1", period_id: 2, currency: "USDT" },
  ];
  for (const body of invalid) {
    reset();
    assertInvalid(await purchaseHeleketRoute.POST(post(path, body)));
  }
  reset();
  const input = { plan_id: 5, period_id: 6, currency: "USDT", device_addon_quantity: 2, is_gift: true };
  const invoice = { provider: "heleket", currency: "USDT" };
  queuePayload(invoice);
  const response = await purchaseHeleketRoute.POST(post(path, input));
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), invoice);
  assert.equal(harness.calls.length, 1);
  assert.deepEqual(harness.calls[0], { fn: "purchaseHeleket", token: "test-session", input });
});

test("shortfall route rejects malformed or unsupported provider/method pairs before upstream", async () => {
  const path = "/api/cabinet/subscription/purchase/topup-shortfall";
  const base = {
    plan_id: 10,
    period_id: 20,
    payment_provider: "platega",
    payment_method: "crypto",
  };
  const invalid = [
    "{", null, [], {},
    { ...base, payment_provider: "stars", payment_method: "stars" },
    { ...base, payment_provider: "unknown" },
    { ...base, payment_provider: null },
    { ...base, plan_id: "10" },
    { ...base, plan_id: 0 },
    { ...base, period_id: "20" },
    { ...base, device_addon_quantity: -1 },
    { ...base, device_addon_quantity: 0.5 },
    { ...base, is_gift: 1 },
    ...["ru_card", "card", "mir_card", "world_card", "erip", "toString", "constructor", "__proto__", "yoomoney", ""]
      .map((payment_method) => ({ ...base, payment_method })),
    ...["sbp", "card_mir", "yoomoney", "stars", "toString", null, 2]
      .map((payment_method) => ({
        ...base,
        payment_provider: "heleket",
        payment_method,
        payment_currency: "USDT",
      })),
    { ...base, payment_provider: "heleket", payment_method: "crypto" },
    { ...base, payment_provider: "heleket", payment_method: "crypto", payment_currency: "" },
    { ...base, payment_provider: "heleket", payment_method: "crypto", payment_currency: "BTC" },
    { ...base, payment_provider: "moxin", payment_method: "card_mir" },
    { ...base, payment_provider: "2328pay", payment_method: "sbp" },
    { ...base, payment_provider: "cispay", payment_method: "yoomoney" },
    { ...base, payment_provider: "anore", payment_method: "world_card" },
    { ...base, payment_provider: "rollypay", payment_method: "yoomoney" },
  ];
  for (const body of invalid) {
    reset();
    assertInvalid(await shortfallRoute.POST(post(path, body)));
  }
});

test("shortfall route accepts every hosted provider and preserves selected method, currency and gift flag", async () => {
  const path = "/api/cabinet/subscription/purchase/topup-shortfall";
  const cases: [string, string, string | undefined][] = [
    ["heleket", "crypto", "USDT"],
    ["platega", "sbp", undefined],
    ["platega", "card_mir", undefined],
    ["platega", "crypto", undefined],
    ["moxin", "sbp", undefined],
    ["moxin", "crypto", undefined],
    ["2328pay", "crypto", undefined],
    ["cispay", "sbp", undefined],
    ["cispay", "card_mir", undefined],
    ["cispay", "crypto", undefined],
    ["anore", "sbp", undefined],
    ["anore", "card_mir", undefined],
    ["anore", "yoomoney", undefined],
    ["anore", "crypto", undefined],
    ["rollypay", "sbp", undefined],
    ["rollypay", "card_mir", undefined],
    ["rollypay", "crypto", undefined],
  ];
  for (const [provider, methodKey, currency] of cases) {
    reset();
    const requestBody = {
      plan_id: 10,
      period_id: 20,
      payment_provider: provider,
      payment_method: methodKey,
      ...(currency ? { payment_currency: currency } : {}),
      device_addon_quantity: 1,
      is_gift: true,
    };
    const payload = { provider, payment_id: 7 };
    queuePayload(payload);
    const response = await shortfallRoute.POST(post(path, requestBody));
    assert.equal(response.status, 200, `${provider}/${methodKey}`);
    assert.deepEqual(await response.json(), payload);
    assert.equal(harness.calls.length, 1, `${provider}/${methodKey}`);
    assert.equal(harness.calls[0].fn, "purchaseTopupShortfall");
    assert.deepEqual(harness.calls[0], {
      fn: "purchaseTopupShortfall",
      token: "test-session",
      input: requestBody,
    });
  }

  for (const alias of ["card", "mir_card"]) {
    reset();
    const payload = { provider: "rollypay", payment_id: 8 };
    queuePayload(payload);
    const response = await shortfallRoute.POST(post(path, {
      plan_id: 10,
      period_id: 20,
      payment_provider: "rollypay",
      payment_method: alias,
      is_gift: false,
    }));
    assert.equal(response.status, 200);
    assert.deepEqual(harness.calls[0], {
      fn: "purchaseTopupShortfall",
      token: "test-session",
      input: {
        plan_id: 10,
        period_id: 20,
        payment_provider: "rollypay",
        payment_method: "card_mir",
        is_gift: false,
      },
    });
  }
});

test("payment routes preserve cooldown, Turnstile and upstream error details", async () => {
  reset();
  queueError(429, "cooldown:42", 42);
  const cooldown = await shortfallRoute.POST(post("/api/cabinet/subscription/purchase/topup-shortfall", {
    plan_id: 10,
    period_id: 20,
    payment_provider: "platega",
    payment_method: "crypto",
  }));
  assert.equal(cooldown.status, 429);
  assert.equal(cooldown.headers.get("retry-after"), "42");
  assert.deepEqual(await cooldown.json(), { error: "payment_cooldown", retry_after: 42 });
  assert.equal(harness.calls.length, 1);

  reset();
  const challenge = { detail: "turnstile_required", captcha_required: true, captcha_challenge: "signed-challenge" };
  queueError(403, challenge, 15);
  const guarded = await topupHeleketRoute.POST(post("/api/cabinet/balance/topup/heleket", {
    amount: 100,
    currency: "USDT",
  }));
  assert.equal(guarded.status, 403);
  assert.equal(guarded.headers.get("retry-after"), "15");
  assert.deepEqual(await guarded.json(), challenge);
  assert.equal(harness.calls.length, 1);

  reset();
  queueError(503, "platega_configuration_error");
  const plategaFailure = await topupPlategaRoute.POST(post("/api/cabinet/balance/topup/platega", {
    amount: 100,
    method_id: 11,
  }));
  assert.equal(plategaFailure.status, 503);
  assert.deepEqual(await plategaFailure.json(), {
    error: "topup_failed",
    detail: "platega_configuration_error",
  });
  assert.equal(harness.calls.length, 1);

  reset();
  queueError(503, "heleket_configuration_error");
  const heleketFailure = await purchaseHeleketRoute.POST(post("/api/cabinet/subscription/purchase/heleket", {
    plan_id: 10,
    period_id: 20,
    currency: "USDT",
  }));
  assert.equal(heleketFailure.status, 503);
  assert.deepEqual(await heleketFailure.json(), {
    error: "purchase_failed",
    detail: "heleket_configuration_error",
  });
  assert.equal(harness.calls.length, 1);

  reset();
  queueError(400, "provider_not_supported_for_shortfall_topup");
  const shortfallFailure = await shortfallRoute.POST(post("/api/cabinet/subscription/purchase/topup-shortfall", {
    plan_id: 10,
    period_id: 20,
    payment_provider: "moxin",
    payment_method: "sbp",
  }));
  assert.equal(shortfallFailure.status, 400);
  assert.deepEqual(await shortfallFailure.json(), {
    error: "topup_shortfall_failed",
    detail: "provider_not_supported_for_shortfall_topup",
  });
  assert.equal(harness.calls.length, 1);
});

test("RollyPay routes and shortfall reject prototype keys before upstream", async () => {
  const prototypeKeys = ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf"];
  for (const payment_method of prototypeKeys) {
    reset();
    assertInvalid(await topupRollyPayRoute.POST(post(
      "/api/cabinet/balance/topup/rollypay",
      { amount: "100.00", payment_method },
    )));
    reset();
    assertInvalid(await purchaseRollyPayRoute.POST(post(
      "/api/cabinet/subscription/purchase/rollypay",
      { plan_id: 10, period_id: 20, payment_method },
    )));
    reset();
    assertInvalid(await shortfallRoute.POST(post(
      "/api/cabinet/subscription/purchase/topup-shortfall",
      { plan_id: 10, period_id: 20, payment_provider: "rollypay", payment_method },
    )));
  }
});

test("Platega shortfall strips currency and Heleket currency respects 32-char limit", async () => {
  reset();
  queuePayload({ provider: "platega", payment_id: 9 });
  const platega = await shortfallRoute.POST(post(
    "/api/cabinet/subscription/purchase/topup-shortfall",
    {
      plan_id: 10,
      period_id: 20,
      payment_provider: "platega",
      payment_method: "crypto",
      payment_currency: "USD",
    },
  ));
  assert.equal(platega.status, 200);
  assert.deepEqual(harness.calls[0].input, {
    plan_id: 10,
    period_id: 20,
    payment_provider: "platega",
    payment_method: "crypto",
  });

  const maxCurrency = `USDT:${"A".repeat(27)}`;
  reset();
  queuePayload({ provider: "heleket", payment_id: 10 });
  const accepted = await topupHeleketRoute.POST(post(
    "/api/cabinet/balance/topup/heleket",
    { amount: 100, currency: maxCurrency },
  ));
  assert.equal(accepted.status, 200);
  reset();
  assertInvalid(await topupHeleketRoute.POST(post(
    "/api/cabinet/balance/topup/heleket",
    { amount: 100, currency: `${maxCurrency}A` },
  )));
  reset();
  assertInvalid(await shortfallRoute.POST(post(
    "/api/cabinet/subscription/purchase/topup-shortfall",
    {
      plan_id: 10,
      period_id: 20,
      payment_provider: "heleket",
      payment_method: "crypto",
      payment_currency: `${maxCurrency}A`,
    },
  )));
});
