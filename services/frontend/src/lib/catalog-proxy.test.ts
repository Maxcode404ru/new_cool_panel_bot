import assert from "node:assert/strict";
import test from "node:test";
import { registerHooks } from "node:module";

const harness: { calls: { path: string; init: RequestInit & { token?: string } }[]; deny: boolean; response: Response } = {
  calls: [], deny: false, response: new Response(),
};
(globalThis as typeof globalThis & { __catalogHarness: typeof harness }).__catalogHarness = harness;
registerHooks({ resolve(specifier, context, nextResolve) {
  const mocks: Record<string, string> = {
    "@/lib/api/client": `export class BackendError extends Error { constructor(status){super();this.status=status} } export class BackendUnreachableError extends Error {} export async function backendFetch(path,init){const h=globalThis.__catalogHarness;h.calls.push({path,init});return h.response}`,
    "@/lib/route-guard": `import {NextResponse} from 'next/server.js'; export async function requireAdminSession(){return globalThis.__catalogHarness.deny ? NextResponse.json({error:'unauthorized'},{status:401}) : {token:'test-token'}}`,
    "@/lib/turnstile-error-response": `export function turnstileErrorResponse(){return null}`,
  };
  if (mocks[specifier]) return { url: `data:text/javascript,${encodeURIComponent(mocks[specifier])}`, shortCircuit: true };
  if (specifier === "@/lib/qr-code") return { url: new URL("./qr-code.ts", import.meta.url).href, shortCircuit: true };
  if (specifier === "next/server" || specifier === "next/server.js") return nextResolve("next/server.js", { ...context, parentURL: import.meta.url });
  return nextResolve(specifier, context);
} });
const flagRoute = await import("../app/api/flags/[code]/route.ts");
const qrRoute = await import("../app/api/branding/qr/route.ts");
const { locationsProxy } = await import("./admin-locations-proxy.ts");
const { adminOrderProxy } = await import("./admin-order-proxy.ts");
function reset(response: Response) { harness.calls = []; harness.deny = false; harness.response = response; }

test("flag proxy only serves validated local SVG with cache and nosniff", async () => {
  reset(new Response("<svg/>", { headers: { "content-type": "image/svg+xml", "cache-control": "public, max-age=31536000" } }));
  const response = await flagRoute.GET(new Request("https://example.test/api/flags/gb-eng.svg"), { params: Promise.resolve({ code: "gb-eng.svg" }) });
  assert.equal(response.status, 200); assert.equal(response.headers.get("x-content-type-options"), "nosniff");
  assert.equal(response.headers.get("cache-control"), "public, max-age=31536000");
  assert.equal(harness.calls[0].path, "/flags/gb-eng.svg");
  assert.equal((await flagRoute.GET(new Request("https://example.test"), { params: Promise.resolve({ code: "bad.svg" }) })).status, 404);
  assert.equal(harness.calls.length, 1);
});
test("QR forwards valid theme without internal credentials and rejects unknown themes", async () => {
  reset(new Response("png", { headers: { "content-type": "image/png" } }));
  const response = await qrRoute.GET(new Request("https://example.test/api/branding/qr?data=abc&theme=dark"));
  assert.equal(response.status, 200); assert.equal(harness.calls[0].path, "/branding/qr?data=abc&theme=dark");
  assert.equal(new Headers(harness.calls[0].init.headers).has("x-internal-key"), false);
  assert.equal((await qrRoute.GET(new Request("https://example.test/api/branding/qr?data=abc&theme=other"))).status, 400);
  assert.equal(harness.calls.length, 1);
});
test("location mutations enforce admin and forward only allowed fields", async () => {
  reset(Response.json({ id: 1 }, { status: 201 }));
  const request = () => new Request("https://example.test", { method: "POST", body: JSON.stringify({ squad_id: "s", name: "One", country_code: "us", extra: "ignored" }) });
  harness.deny = true; assert.equal((await locationsProxy(request(), "POST")).status, 401); assert.equal(harness.calls.length, 0);
  harness.deny = false; assert.equal((await locationsProxy(request(), "POST")).status, 201);
  assert.deepEqual(JSON.parse(String(harness.calls[0].init.body)), { squad_id: "s", name: "One", country_code: "us" });
  assert.equal(harness.calls[0].init.token, "test-token");
  reset(Response.json({ detail: "duplicate_location" }, { status: 409 }));
  const error = await locationsProxy(request(), "POST"); assert.equal(error.status, 409); assert.deepEqual(await error.json(), { error: "duplicate_location" });
  reset(Response.json({ detail: [{ loc: ["body", "name"], type: "string_too_short" }] }, { status: 422 }));
  const validation = await locationsProxy(request(), "POST"); assert.deepEqual(await validation.json(), { error: "invalid_location_name" });
});

test("ordering requires admin, forwards expected order and preserves conflict", async () => {
  const request = () => new Request("https://example.test", { method: "PUT", body: JSON.stringify({ expected_squad_ids: ["a", "b"], squad_ids: ["b", "a"], ignored: true }) });
  reset(Response.json([{ id: "b" }, { id: "a" }]));
  harness.deny = true; assert.equal((await adminOrderProxy(request(), "squads", "PUT")).status, 401); assert.equal(harness.calls.length, 0);
  harness.deny = false; assert.equal((await adminOrderProxy(request(), "squads", "PUT")).status, 200);
  assert.equal(harness.calls[0].path, "/admin/squads/order");
  assert.deepEqual(JSON.parse(String(harness.calls[0].init.body)), { expected_squad_ids: ["a", "b"], squad_ids: ["b", "a"] });
  reset(Response.json({ detail: "stale_location_order" }, { status: 409 }));
  const conflict = await adminOrderProxy(new Request("https://example.test", { method: "PUT", body: JSON.stringify({ squad_id: "s", expected_location_ids: [1, 2], location_ids: [2, 1] }) }), "locations", "PUT");
  assert.equal(conflict.status, 409); assert.deepEqual(await conflict.json(), { error: "stale_location_order" });
  reset(Response.json({ detail: [{ loc: ["body", "squad_ids"] }] }, { status: 422 }));
  const invalid = await adminOrderProxy(request(), "squads", "PUT");
  assert.equal(invalid.status, 422); assert.deepEqual(await invalid.json(), { error: "invalid_squad_order" });
});
