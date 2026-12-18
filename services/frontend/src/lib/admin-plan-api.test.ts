import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";
import type { AdminPlanInput, AdminPlanType } from "./api/admin-plans";

const harness = {
  version: "1.17.1",
  calls: [] as { url: string; method: string; body: Record<string, unknown>; authorization: string | null }[],
  deniedStatus: 0,
  response: null as Response | null,
};
Reflect.set(globalThis, "__adminPlanApiHarness", harness);
const apiUrl = (name: string) => new URL(`./api/${name}.ts`, import.meta.url).href;
const mocks: Record<string, string> = {
  "next/headers": `export async function headers() { return new Headers(); }
    export async function cookies() { return { get() { return undefined; } }; }`,
  "@/lib/route-guard": `import { NextResponse } from "next/server.js";
    export async function requireAdminSession() {
      const h = globalThis.__adminPlanApiHarness;
      return h.deniedStatus ? NextResponse.json({ error: "forbidden" }, { status: h.deniedStatus })
        : { token: "synthetic-admin-token", session: { permissions: ["admin"] } };
    }`,
  "@/lib/api": `export * from ${JSON.stringify(apiUrl("admin-plans"))};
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
    if (specifier === "./backend-request" && [apiUrl("client"), apiUrl("admin-plans")].includes(context.parentURL ?? "")) {
      const source = `export const BACKEND_UPLOAD_TIMEOUT_MS = 60000;
        export async function requestBackend(url, init) {
          const h = globalThis.__adminPlanApiHarness;
          const body = JSON.parse(init.body);
          h.calls.push({ url, method: init.method, body, authorization: new Headers(init.headers).get("authorization") });
          if (h.response) { const response = h.response; h.response = null; return response; }
          if (h.version === "1.17.1" && init.method === "POST" && typeof body.white_lists_enabled !== "boolean") {
            return Response.json({ detail: [{ type: "missing", loc: ["body", "white_lists_enabled"] }] }, { status: 422 });
          }
          const plan = { ...body, id: 7, icon_source_url: null, location_categories: body.location_categories ?? [] };
          if (h.version === "1.17.1") plan.white_lists_enabled = init.method === "POST" ? body.white_lists_enabled : true;
          else delete plan.white_lists_enabled;
          return Response.json(plan);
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
const createRoute = await import("../app/api/cabinet/admin/plans/route.ts");
const updateRoute = await import("../app/api/cabinet/admin/plans/[id]/route.ts");
const { isValidAdminPlanInput } = await import("./admin-plan-validation.ts");

function input(planType: AdminPlanType): AdminPlanInput {
  return {
    plan_type: planType, name_ru: "Тест", name_en: "Test", icon_source_url: null,
    is_active: true, sort_order: 100, traffic_limit_bytes: 100 * 1024 ** 3,
    device_limit_default: 3, device_limit_max: planType === "periodic" ? 3 : null,
    device_addon_price_per_30_days: planType === "periodic" ? "0.00" : null,
    traffic_addon_enabled: false, traffic_addon_price_per_gb: null,
    traffic_reset_mode: planType === "periodic" ? "global_monthly" : null,
    daily_price: planType === "daily" ? "100.00" : null,
    trial_days: planType === "trial" ? 3 : null,
    trial_carry_over_enabled: planType === "trial" ? false : null,
    squad_ids: [], periods: planType === "periodic" ? [{ duration_days: 30, price: "100.00" }] : [],
    is_archived: false, privilege_ids: [],
  };
}

function reset(version = "1.17.1") {
  harness.version = version;
  harness.calls = [];
  harness.deniedStatus = 0;
  harness.response = null;
}

async function save(method: "POST" | "PATCH", body: unknown): Promise<Response> {
  const request = new Request("https://frontend.invalid/api/cabinet/admin/plans", {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  return method === "POST" ? createRoute.POST(request)
    : updateRoute.PATCH(request, { params: Promise.resolve({ id: "7" }) });
}

for (const version of ["1.17.1", "2.0.0"]) {
  for (const planType of ["trial", "periodic", "daily"] as const) {
    test(`admin plan create: ${planType} works with backend ${version} without a browser legacy field`, async () => {
      reset(version);
      const body = input(planType);
      assert.equal(isValidAdminPlanInput(body, false), true);
      assert.equal(Object.hasOwn(body, "white_lists_enabled"), false);
      const response = await save("POST", body);
      assert.equal(response.status, 200);
      const saved = await response.json();
      assert.equal(saved.id, 7);
      assert.equal(saved.plan_type, planType);
      assert.deepEqual(saved.location_categories, []);
      assert.equal(Object.hasOwn(saved, "white_lists_enabled"), version === "1.17.1");
      assert.equal(harness.calls.length, 1);
      assert.equal(harness.calls[0].url, "https://backend.invalid/api/admin/plans");
      assert.equal(harness.calls[0].method, "POST");
      assert.equal(harness.calls[0].authorization, "Bearer synthetic-admin-token");
      assert.deepEqual(harness.calls[0].body, { ...body, white_lists_enabled: false });
      assert.equal(Object.hasOwn(body, "white_lists_enabled"), false);
    });
  }

  test(`admin plan update: preserves omitted settings with backend ${version}`, async () => {
    reset(version);
    const body = { name_ru: "Новое название" };
    const response = await save("PATCH", body);
    assert.equal(response.status, 200);
    assert.equal((await response.json()).name_ru, body.name_ru);
    assert.equal(harness.calls.length, 1);
    assert.equal(harness.calls[0].url, "https://backend.invalid/api/admin/plans/7");
    assert.deepEqual(harness.calls[0].body, body);
    assert.equal(Object.hasOwn(harness.calls[0].body, "white_lists_enabled"), false);
  });
}

for (const method of ["POST", "PATCH"] as const) {
  for (const status of [401, 403]) {
    test(`admin plan ${method}: rejected session ${status} never reaches backend`, async () => {
      reset();
      harness.deniedStatus = status;
      assert.equal((await save(method, input("periodic"))).status, status);
      assert.equal(harness.calls.length, 0);
    });
  }

  test(`admin plan ${method}: legacy location writes are stripped`, async () => {
    reset();
    assert.equal((await save(method, { ...input("periodic"), location_categories: [{ name: "old", locations: [] }] })).status, 200);
    assert.equal(Object.hasOwn(harness.calls[0].body, "location_categories"), false);
  });

  for (const status of [422, 503]) {
    test(`admin plan ${method}: upstream ${status} is returned without retrying the mutation`, async () => {
      reset();
      harness.response = Response.json({ detail: "private-backend-detail" }, { status });
      const response = await save(method, input("periodic"));
      assert.equal(response.status, status);
      assert.deepEqual(await response.json(), { error: method === "POST" ? "create_failed" : "update_failed" });
      assert.equal(harness.calls.length, 1);
    });
  }

  test(`admin plan ${method}: an occupied plan name maps to a specific error`, async () => {
    reset();
    harness.response = Response.json({ detail: "duplicate_plan_name" }, { status: 409 });
    const response = await save(method, input("periodic"));
    assert.equal(response.status, 409);
    assert.deepEqual(await response.json(), { error: "duplicate_plan_name" });
    assert.equal(harness.calls.length, 1);
  });

  test(`admin plan ${method}: a name without a derivable key maps to a specific error`, async () => {
    reset();
    harness.response = Response.json({ detail: "invalid_plan_name" }, { status: 422 });
    const response = await save(method, input("periodic"));
    assert.equal(response.status, 422);
    assert.deepEqual(await response.json(), { error: "invalid_plan_name" });
    assert.equal(harness.calls.length, 1);
  });

  test(`admin plan ${method}: Turnstile challenge and retry timing survive the compatibility bridge`, async () => {
    reset();
    const challenge = { detail: "turnstile_required", captcha_required: true, captcha_challenge: "synthetic-challenge" };
    harness.response = Response.json(challenge, { status: 403, headers: { "Retry-After": "15" } });
    const response = await save(method, input("periodic"));
    assert.equal(response.status, 403);
    assert.equal(response.headers.get("retry-after"), "15");
    assert.deepEqual(await response.json(), challenge);
    assert.equal(harness.calls.length, 1);
  });
}
