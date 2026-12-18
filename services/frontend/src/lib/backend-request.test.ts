import assert from "node:assert/strict";
import test from "node:test";
import {
  BackendRequestFailedError,
  backendPathForLog,
  describeFetchFailure,
  formatBackendFailure,
  isProxyFailureResponse,
  requestBackend,
  type FetchImpl,
} from "./api/backend-request.ts";

const URL_ME = "http://backend:8080/api/me";

function socketError(code: string, message: string): TypeError {
  return new TypeError("fetch failed", { cause: Object.assign(new Error(message), { code }) });
}

// Never answers; rejects with the abort reason like undici's fetch does.
const hangingFetch: FetchImpl = (_input, init) => new Promise((_resolve, reject) => {
  init.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
});

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function html(status: number): Response {
  return new Response("<html><body>502 Bad Gateway</body></html>", {
    status,
    headers: { "Content-Type": "text/html" },
  });
}

test("classifies only non-JSON 502/503/504 as reverse-proxy failures", () => {
  assert.equal(isProxyFailureResponse(html(502)), true);
  assert.equal(isProxyFailureResponse(html(503)), true);
  assert.equal(isProxyFailureResponse(html(504)), true);
  assert.equal(isProxyFailureResponse(new Response(null, { status: 502 })), true);

  // Backend JSON keeps its meaning: maintenance, auth, Turnstile, errors.
  assert.equal(isProxyFailureResponse(json(503, { detail: "maintenance_active" })), false);
  assert.equal(isProxyFailureResponse(json(502, { detail: "payment_provider_error" })), false);
  assert.equal(isProxyFailureResponse(json(401, { detail: "invalid_token" })), false);
  assert.equal(isProxyFailureResponse(json(403, { detail: "banned" })), false);
  assert.equal(isProxyFailureResponse(json(403, { detail: { code: "turnstile_required" } })), false);
  assert.equal(isProxyFailureResponse(json(429, { detail: { code: "turnstile_required" } })), false);
  assert.equal(isProxyFailureResponse(html(500)), false);
  assert.equal(isProxyFailureResponse(json(200, {})), false);
});

test("describes the undici cause of a failed fetch", () => {
  assert.equal(describeFetchFailure(socketError("UND_ERR_SOCKET", "other side closed")), "UND_ERR_SOCKET other side closed");
  assert.equal(
    describeFetchFailure(socketError("UND_ERR_CONNECT_TIMEOUT", "Connect Timeout Error")),
    "UND_ERR_CONNECT_TIMEOUT Connect Timeout Error",
  );
  assert.equal(describeFetchFailure(new DOMException("This operation was aborted", "AbortError")), "AbortError This operation was aborted");
  assert.equal(describeFetchFailure(new DOMException("Backend response timed out", "TimeoutError")), "TimeoutError Backend response timed out");
  assert.equal(describeFetchFailure(new TypeError("fetch failed")), "TypeError fetch failed");
  assert.equal(describeFetchFailure("boom"), "unknown error");
  assert.equal(describeFetchFailure(socketError("ECONNRESET", "x".repeat(500))).length, 201);
});

test("logs the backend path without the query string", () => {
  assert.equal(backendPathForLog("http://backend:8080/api/admin/support/stream?token=secret"), "/api/admin/support/stream");
  assert.equal(backendPathForLog("/api/me?x=1#frag"), "/api/me");
  assert.equal(
    formatBackendFailure({
      source: "backend-fetch",
      method: "GET",
      path: "/api/me",
      elapsedMs: 15000.4,
      cause: "TimeoutError Backend response timed out",
      attempt: { number: 1, of: 2, retrying: true },
    }),
    "[backend-fetch] GET /api/me failed after 15000 ms (attempt 1/2, retrying): TimeoutError Backend response timed out",
  );
  assert.equal(
    formatBackendFailure({ source: "backend-fetch", method: "POST", path: "/api/me", elapsedMs: 3, cause: "ECONNRESET" }),
    "[backend-fetch] POST /api/me failed after 3 ms: ECONNRESET",
  );
});

test("gives up when response headers do not arrive within the bound", async () => {
  const lines: string[] = [];
  const startedAt = Date.now();

  await assert.rejects(
    requestBackend(URL_ME, { method: "POST" }, { timeoutMs: 60, fetchImpl: hangingFetch, log: (line) => void lines.push(line) }),
    (error: unknown) => error instanceof BackendRequestFailedError && error.reason.startsWith("TimeoutError"),
  );

  assert.ok(Date.now() - startedAt < 1_000);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /^\[backend-fetch\] POST \/api\/me failed after \d+ ms: TimeoutError Backend response timed out$/);
});

test("retries a GET once on a new request after a socket error", async () => {
  const lines: string[] = [];
  let calls = 0;
  const response = await requestBackend(URL_ME, { method: "GET" }, {
    log: (line) => void lines.push(line),
    fetchImpl: async () => {
      calls += 1;
      if (calls === 1) throw socketError("ECONNRESET", "read ECONNRESET");
      return json(200, { ok: true });
    },
  });

  assert.equal(response.status, 200);
  assert.equal(calls, 2);
  assert.equal(lines.length, 1);
  assert.match(lines[0], /^\[backend-fetch\] GET \/api\/me failed after \d+ ms \(attempt 1\/2, retrying\): ECONNRESET read ECONNRESET$/);
});

test("retries a timed-out GET within the same bound", async () => {
  const lines: string[] = [];
  let calls = 0;
  const startedAt = Date.now();
  const response = await requestBackend(URL_ME, {}, {
    timeoutMs: 300,
    timeoutRetryReserveMs: 100,
    log: (line) => void lines.push(line),
    fetchImpl: (input, init) => {
      calls += 1;
      return calls === 1 ? hangingFetch(input, init) : Promise.resolve(json(200, {}));
    },
  });

  assert.equal(response.status, 200);
  assert.equal(calls, 2);
  assert.ok(Date.now() - startedAt < 300);
  assert.match(lines[0], /\(attempt 1\/2, retrying\): TimeoutError/);
});

test("a short explicit bound gives the whole bound to one attempt", async () => {
  const lines: string[] = [];
  let calls = 0;
  const startedAt = Date.now();
  await assert.rejects(
    requestBackend(URL_ME, {}, {
      timeoutMs: 200,
      timeoutRetryReserveMs: 100,
      log: (line) => void lines.push(line),
      fetchImpl: (input, init) => {
        calls += 1;
        return hangingFetch(input, init);
      },
    }),
    BackendRequestFailedError,
  );

  assert.equal(calls, 1);
  assert.ok(Date.now() - startedAt >= 190);
  assert.match(lines[0], /^\[backend-fetch\] GET \/api\/me failed after \d+ ms \(attempt 1\/2\): TimeoutError/);
});

test("fails after the single GET retry also fails", async () => {
  const lines: string[] = [];
  let calls = 0;
  await assert.rejects(
    requestBackend(URL_ME, { method: "GET" }, {
      log: (line) => void lines.push(line),
      fetchImpl: async () => {
        calls += 1;
        throw socketError("UND_ERR_SOCKET", "other side closed");
      },
    }),
    BackendRequestFailedError,
  );

  assert.equal(calls, 2);
  assert.equal(lines.length, 2);
  assert.match(lines[1], /\(attempt 2\/2\): UND_ERR_SOCKET other side closed$/);
});

test("does not retry non-idempotent requests", async () => {
  let calls = 0;
  await assert.rejects(
    requestBackend(URL_ME, { method: "POST", body: "{}" }, {
      log: () => undefined,
      fetchImpl: async () => {
        calls += 1;
        throw socketError("ECONNRESET", "read ECONNRESET");
      },
    }),
    BackendRequestFailedError,
  );
  assert.equal(calls, 1);
});

test("turns a reverse-proxy 502 into a failure without retrying", async () => {
  const lines: string[] = [];
  let calls = 0;
  await assert.rejects(
    requestBackend(URL_ME, { method: "GET" }, {
      log: (line) => void lines.push(line),
      fetchImpl: async () => {
        calls += 1;
        return html(502);
      },
    }),
    (error: unknown) => error instanceof BackendRequestFailedError && error.reason === "HTTP 502 from reverse proxy",
  );
  assert.equal(calls, 1);
  assert.match(lines[0], /^\[backend-fetch\] GET \/api\/me failed after \d+ ms: HTTP 502 from reverse proxy$/);
});

test("passes backend JSON errors through unchanged", async () => {
  const response = await requestBackend(URL_ME, {}, {
    log: () => assert.fail("backend JSON errors must not be logged as failures"),
    fetchImpl: async () => json(503, { detail: "maintenance_active" }),
  });
  assert.equal(response.status, 503);
  assert.deepEqual(await response.json(), { detail: "maintenance_active" });
});

test("does not bound the body once headers arrive, so SSE keeps streaming", async () => {
  const encoder = new TextEncoder();
  const response = await requestBackend(URL_ME, {}, {
    timeoutMs: 40,
    log: () => assert.fail("a streaming body must not be cut"),
    fetchImpl: async (_input, init) => new Response(new ReadableStream<Uint8Array>({
      async start(controller) {
        await new Promise((resolve) => setTimeout(resolve, 120));
        if (init.signal?.aborted) {
          controller.error(init.signal.reason);
          return;
        }
        controller.enqueue(encoder.encode("event: ping\n\n"));
        controller.close();
      },
    }), { headers: { "Content-Type": "text/event-stream" } }),
  });

  assert.equal(await response.text(), "event: ping\n\n");
});

test("a caller abort fails without logging or retrying", async () => {
  const caller = new AbortController();
  let calls = 0;
  const pending = requestBackend(URL_ME, { signal: caller.signal }, {
    log: () => assert.fail("a client disconnect is not a backend failure"),
    fetchImpl: (input, init) => {
      calls += 1;
      return hangingFetch(input, init);
    },
  });
  caller.abort();

  await assert.rejects(pending, (error: unknown) => error instanceof BackendRequestFailedError && error.reason === "request cancelled");
  assert.equal(calls, 1);
});

test("logs a reachability failure as information, not as a warning", async () => {
  const infos: string[] = [];
  const warnings: string[] = [];
  const originalInfo = console.info;
  const originalWarn = console.warn;
  console.info = (...args: unknown[]) => void infos.push(args.map(String).join(" "));
  console.warn = (...args: unknown[]) => void warnings.push(args.map(String).join(" "));

  try {
    await assert.rejects(
      requestBackend(URL_ME, {}, {
        fetchImpl: async () => {
          throw socketError("ECONNREFUSED", "connect ECONNREFUSED 172.22.0.5:8080");
        },
      }),
      BackendRequestFailedError,
    );
  } finally {
    console.info = originalInfo;
    console.warn = originalWarn;
  }

  // The warning reporter forwards `console.warn` to the backend as an error
  // report; a backend restart must not produce one.
  assert.deepEqual(warnings, []);
  assert.equal(infos.length, 2);
  assert.match(
    infos[0],
    /^\[backend-fetch\] GET \/api\/me failed after \d+ ms \(attempt 1\/2, retrying\): ECONNREFUSED connect ECONNREFUSED 172\.22\.0\.5:8080$/,
  );
});
