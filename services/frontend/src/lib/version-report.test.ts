import assert from "node:assert/strict";
import test from "node:test";
import { FRONTEND_VERSION } from "./app-version.ts";
import { reportFrontendVersion } from "./version-report.ts";

const originalFetch = globalThis.fetch;

function setEnvironment(values: Record<string, string | undefined>): Record<string, string | undefined> {
  const previous: Record<string, string | undefined> = {};
  for (const [key, value] of Object.entries(values)) {
    previous[key] = process.env[key];
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  return previous;
}

function restoreEnvironment(previous: Record<string, string | undefined>): void {
  for (const [key, value] of Object.entries(previous)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
}

test("reportFrontendVersion posts the frontend version with the runtime key", async () => {
  const previous = setEnvironment({
    BACKEND_INTERNAL_URL: "http://backend.test:8080",
    INTERNAL_API_KEY: "runtime-key",
    NEXT_PUBLIC_INTERNAL_API_KEY: "public-key-must-not-be-used",
  });
  const originalInfo = console.info;
  const originalWarn = console.warn;
  let request: { url: string; init: RequestInit } | null = null;

  globalThis.fetch = (async (input, init) => {
    request = { url: String(input), init: init ?? {} };
    return new Response(null, { status: 204 });
  }) as typeof fetch;
  console.info = () => undefined;
  console.warn = () => undefined;

  try {
    await reportFrontendVersion();
  } finally {
    globalThis.fetch = originalFetch;
    console.info = originalInfo;
    console.warn = originalWarn;
    restoreEnvironment(previous);
  }

  const capturedRequest = request as { url: string; init: RequestInit } | null;
  assert.ok(capturedRequest, "version report did not issue a request");
  assert.equal(capturedRequest.url, "http://backend.test:8080/api/system/version");
  assert.equal(new Headers(capturedRequest.init.headers).get("X-Internal-Key"), "runtime-key");
  assert.equal(new Headers(capturedRequest.init.headers).get("NEXT_PUBLIC_INTERNAL_API_KEY"), null);
  assert.deepEqual(JSON.parse(String(capturedRequest.init.body)), {
    service: "frontend",
    version: FRONTEND_VERSION,
  });
});

test("reportFrontendVersion tolerates a temporary backend failure without warning", async () => {
  const previous = setEnvironment({
    BACKEND_INTERNAL_URL: "http://backend.test:8080",
    INTERNAL_API_KEY: "runtime-key",
    NEXT_PUBLIC_INTERNAL_API_KEY: undefined,
  });
  const originalWarn = console.warn;
  const originalInfo = console.info;
  const warnings: string[] = [];
  const infos: string[] = [];
  let attempts = 0;

  globalThis.fetch = (async () => {
    attempts += 1;
    if (attempts === 1) {
      throw new TypeError("fetch failed", {
        cause: Object.assign(new Error("connect ECONNREFUSED 10.0.0.2:8080"), { code: "ECONNREFUSED" }),
      });
    }
    return new Response(null, { status: 204 });
  }) as typeof fetch;
  console.warn = (...args: unknown[]) => void warnings.push(args.map(String).join(" "));
  console.info = (...args: unknown[]) => void infos.push(args.map(String).join(" "));

  try {
    await reportFrontendVersion();
  } finally {
    globalThis.fetch = originalFetch;
    console.warn = originalWarn;
    console.info = originalInfo;
    restoreEnvironment(previous);
  }

  assert.equal(attempts, 2);
  assert.deepEqual(warnings, []);
  assert.match(
    infos[0],
    /^\[version-report\] POST \/api\/system\/version failed after \d+ ms \(attempt 1\/3, retrying\): ECONNREFUSED connect ECONNREFUSED 10\.0\.0\.2:8080$/,
  );
  assert.equal(infos[1], `[version-report] frontend ${FRONTEND_VERSION} reported`);
});
