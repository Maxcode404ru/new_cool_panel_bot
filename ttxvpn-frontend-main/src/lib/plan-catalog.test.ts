import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  names: { ru: "PLUS", en: "PLUS EN" },
  calls: [] as { url: string; init: RequestInit }[],
  cached: null as unknown,
  status: 200,
};
Reflect.set(globalThis, "__planCatalogHarness", harness);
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
        const h = globalThis.__planCatalogHarness;
        h.calls.push({ url, init });
        if (h.status !== 200) return Response.json({ detail: "unavailable" }, { status: h.status });
        const lang = new URL(url).searchParams.get("lang") ?? "ru";
        const plans = [{ id: 2, name: "STANDARD", display_name: h.names[lang], price: "149.00", periods: [] }];
        if (init.cache === "no-store") return Response.json(plans);
        h.cached ??= plans;
        return Response.json(h.cached);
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
const { fetchPlans } = await import("./api/plans.ts");
const { BackendError } = await import("./api/client.ts");

test("catalog reads the renamed display label on the next request and preserves the subscription key", async () => {
  const [before] = await fetchPlans("test-session", "ru");
  assert.equal(before.display_name, "PLUS");
  harness.names.ru = "PLUS UPDATED";
  const [after] = await fetchPlans("test-session", "ru");
  assert.equal(after.display_name, "PLUS UPDATED");
  assert.equal(after.name, "STANDARD");
  assert.equal(after.id, before.id);
  assert.equal(after.price, "149.00");
  for (const { url, init } of harness.calls) {
    assert.equal(url, "https://backend.invalid/api/plans?lang=ru");
    assert.equal(init.cache, "no-store");
    assert.equal(new Headers(init.headers).get("authorization"), "Bearer test-session");
  }
});

test("catalog requests the interface language rather than relying on the account language", async () => {
  const [plan] = await fetchPlans("test-session", "en");
  assert.equal(plan.display_name, "PLUS EN");
  assert.equal(harness.calls.at(-1)?.url, "https://backend.invalid/api/plans?lang=en");
});

test("catalog failures keep the backend status for the existing authorization and error guards", async () => {
  for (const status of [401, 403, 500]) {
    harness.status = status;
    await assert.rejects(fetchPlans("test-session", "ru"), (error: unknown) => error instanceof BackendError && error.status === status);
  }
  harness.status = 200;
});
