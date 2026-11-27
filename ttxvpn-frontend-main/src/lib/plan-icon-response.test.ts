import test from "node:test";
import assert from "node:assert/strict";
import { isVersionedPlanIconUrl, planIconResponse } from "./plan-icon-response.ts";

test("planIconResponse relays exact image bytes without upstream cookies or redirects", async () => {
  const bytes = Uint8Array.of(137, 80, 78, 71);
  const output = await planIconResponse(new Response(bytes, { headers: {
    "Content-Type": "image/png; charset=binary",
    "Set-Cookie": "upstream=secret",
    "Location": "https://cdn.example/icon.png",
    "Cache-Control": "public, max-age=3600",
  } }));
  assert.equal(output.status, 200);
  assert.deepEqual(new Uint8Array(await output.arrayBuffer()), bytes);
  assert.equal(output.headers.get("content-type"), "image/png");
  assert.equal(output.headers.get("cache-control"), "private, no-store");
  assert.equal(output.headers.get("x-content-type-options"), "nosniff");
  assert.equal(output.headers.get("set-cookie"), null);
  assert.equal(output.headers.get("location"), null);
});

test("planIconResponse rejects HTML, SVG and redirects to the original image host", async () => {
  for (const contentType of ["text/html", "image/svg+xml"]) {
    const output = await planIconResponse(new Response("unsafe", { headers: { "Content-Type": contentType } }));
    assert.equal(output.status, 502);
    assert.equal(await output.text(), "");
  }
  const redirect = await planIconResponse(new Response(null, { status: 302, headers: { Location: "https://cdn.example/icon.png" } }));
  assert.equal(redirect.status, 502);
  assert.equal(redirect.headers.get("location"), null);
});

test("planIconResponse preserves client error statuses and does not cache missing icons", async () => {
  for (const status of [401, 403, 404]) {
    const output = await planIconResponse(new Response("upstream details", { status }));
    assert.equal(output.status, status);
    assert.equal(output.headers.get("cache-control"), "private, no-store");
    assert.equal(await output.text(), "");
  }
});

test("planIconResponse forwards rate-limit retry timing and maps upstream failures to 502", async () => {
  const limited = await planIconResponse(new Response(null, { status: 429, headers: { "Retry-After": "45" } }));
  assert.equal(limited.status, 429);
  assert.equal(limited.headers.get("retry-after"), "45");
  assert.equal((await planIconResponse(new Response(null, { status: 503 }))).status, 502);
});

test("planIconResponse lets the browser keep a versioned icon for a year", async () => {
  const image = () => new Response(Uint8Array.of(1), { headers: { "Content-Type": "image/png" } });
  assert.equal((await planIconResponse(image(), true)).headers.get("cache-control"), "private, max-age=31536000, immutable");
  assert.equal((await planIconResponse(image(), false)).headers.get("cache-control"), "private, no-store");
  for (const failure of [new Response(null, { status: 404 }), new Response("x", { headers: { "Content-Type": "text/html" } })]) {
    assert.equal((await planIconResponse(failure, true)).headers.get("cache-control"), "private, no-store");
  }
});

test("isVersionedPlanIconUrl accepts only a positive integer revision", () => {
  assert.equal(isVersionedPlanIconUrl("https://cabinet.example/api/cabinet/plans/1/icon?v=1790877512020"), true);
  for (const query of ["", "?v=", "?v=0", "?v=-1", "?v=1.5", "?v=01", "?v=abc", "?v=99999999999999999999"]) {
    assert.equal(isVersionedPlanIconUrl(`https://cabinet.example/api/cabinet/plans/1/icon${query}`), false, query);
  }
});
