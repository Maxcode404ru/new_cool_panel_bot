import assert from "node:assert/strict";
import test from "node:test";
import { createHealthProbe } from "./health-probe.ts";

test("createHealthProbe coalesces concurrent requests", async () => {
  let resolveFetch: (() => void) | undefined;
  let calls = 0;
  const fetchImpl = async () => {
    calls += 1;
    await new Promise<void>((resolve) => {
      resolveFetch = resolve;
    });
    return new Response(null, { status: 200 });
  };
  const probe = createHealthProbe({ fetchImpl });

  const first = probe("http://backend:8080");
  const second = probe("http://backend:8080");
  assert.equal(calls, 1);
  assert.ok(resolveFetch);
  resolveFetch();

  assert.deepEqual(await Promise.all([first, second]), [{ ok: true }, { ok: true }]);
});

test("createHealthProbe treats an unhealthy readiness response as unavailable", async () => {
  const probe = createHealthProbe({
    fetchImpl: async () => new Response(null, { status: 503 }),
  });

  assert.deepEqual(await probe("http://backend:8080/api/health/ready"), { ok: false, reason: "unhealthy" });
});

test("createHealthProbe caches success and failure until the TTL expires", async () => {
  let currentTime = 1_000;
  let calls = 0;
  const fetchImpl = async () => {
    calls += 1;
    if (calls === 1) throw new Error("backend down");
    return new Response(null, { status: 200 });
  };
  const probe = createHealthProbe({
    fetchImpl,
    now: () => currentTime,
    cacheTtlMs: 2_500,
    log: () => undefined,
  });

  assert.deepEqual(await probe("http://backend:8080"), { ok: false, reason: "unreachable" });
  currentTime += 2_499;
  assert.deepEqual(await probe("http://backend:8080"), { ok: false, reason: "unreachable" });
  assert.equal(calls, 1);

  currentTime += 1;
  assert.deepEqual(await probe("http://backend:8080"), { ok: true });
  assert.equal(calls, 2);
});

test("createHealthProbe logs the path, elapsed time and cause of a thrown fetch", async () => {
  const lines: string[] = [];
  let currentTime = 5_000;
  const probe = createHealthProbe({
    now: () => currentTime,
    log: (line) => void lines.push(line),
    fetchImpl: async () => {
      currentTime += 42;
      throw new TypeError("fetch failed", {
        cause: Object.assign(new Error("getaddrinfo EAI_AGAIN backend"), { code: "EAI_AGAIN" }),
      });
    },
  });

  assert.deepEqual(await probe("http://backend:8080/api/health/ready?probe=1"), { ok: false, reason: "unreachable" });
  assert.deepEqual(lines, [
    "[health-probe] GET /api/health/ready failed after 42 ms: EAI_AGAIN getaddrinfo EAI_AGAIN backend",
  ]);
});

test("createHealthProbe reports a hung readiness check as a timeout", async () => {
  const lines: string[] = [];
  const probe = createHealthProbe({
    timeoutMs: 20,
    log: (line) => void lines.push(line),
    fetchImpl: (_input, init) => new Promise((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
    }),
  });

  assert.deepEqual(await probe("http://backend:8080/api/health/ready"), { ok: false, reason: "unreachable" });
  assert.equal(lines.length, 1);
  assert.match(lines[0], /^\[health-probe\] GET \/api\/health\/ready failed after \d+ ms: TimeoutError Backend response timed out$/);
});

test("createHealthProbe logs an unreachable backend as information, not as a warning", async () => {
  const infos: string[] = [];
  const warnings: string[] = [];
  const originalInfo = console.info;
  const originalWarn = console.warn;
  console.info = (...args: unknown[]) => void infos.push(args.map(String).join(" "));
  console.warn = (...args: unknown[]) => void warnings.push(args.map(String).join(" "));

  try {
    const probe = createHealthProbe({
      fetchImpl: async () => {
        throw new TypeError("fetch failed", {
          cause: Object.assign(new Error("connect ECONNREFUSED 172.22.0.5:8080"), { code: "ECONNREFUSED" }),
        });
      },
    });
    assert.deepEqual(await probe("http://backend:8080/api/health/ready"), { ok: false, reason: "unreachable" });
  } finally {
    console.info = originalInfo;
    console.warn = originalWarn;
  }

  assert.deepEqual(warnings, []);
  assert.equal(infos.length, 1);
  assert.match(
    infos[0],
    /^\[health-probe\] GET \/api\/health\/ready failed after \d+ ms: ECONNREFUSED connect ECONNREFUSED 172\.22\.0\.5:8080$/,
  );
});
