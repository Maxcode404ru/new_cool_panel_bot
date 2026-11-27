import assert from "node:assert/strict";
import type { LookupAddress } from "node:dns";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import test from "node:test";
import {
  BACKEND_KEEP_ALIVE_TIMEOUT_MS,
  createBackendDispatcher,
  createCachingLookup,
  isAddressFailure,
  type CachingLookup,
} from "./api/backend-dispatcher.ts";
import { requestBackend } from "./api/backend-request.ts";

const LOCAL: LookupAddress[] = [{ address: "127.0.0.1", family: 4 }];

type ResolveCallback = (error: NodeJS.ErrnoException | null, addresses: LookupAddress[]) => void;

function dnsError(code: string): NodeJS.ErrnoException {
  return Object.assign(new Error(`getaddrinfo ${code} backend`), { code });
}

function lookupOnce(lookup: CachingLookup, hostname: string, all = true): Promise<LookupAddress[] | string> {
  return new Promise((resolve, reject) => {
    lookup(hostname, { all }, (error, address) => (error ? reject(error) : resolve(address)));
  });
}

function fakeClock(start = 1_000) {
  let current = start;
  return { now: () => current, advance: (ms: number) => void (current += ms) };
}

test("serves a cached DNS answer within the TTL", async () => {
  const clock = fakeClock();
  let queries = 0;
  const lookup = createCachingLookup({
    ttlMs: 60_000,
    now: clock.now,
    resolve: (_hostname, _family, callback) => {
      queries += 1;
      callback(null, LOCAL);
    },
  });

  assert.deepEqual(await lookupOnce(lookup, "backend"), LOCAL);
  clock.advance(59_000);
  assert.deepEqual(await lookupOnce(lookup, "backend"), LOCAL);
  assert.equal(await lookupOnce(lookup, "backend", false), "127.0.0.1");
  assert.equal(queries, 1);
});

test("shares one DNS query between concurrent lookups", async () => {
  let queries = 0;
  let answer: (() => void) | undefined;
  const lookup = createCachingLookup({
    resolve: (_hostname, _family, callback) => {
      queries += 1;
      answer = () => callback(null, LOCAL);
    },
  });

  const pending = [lookupOnce(lookup, "backend"), lookupOnce(lookup, "backend")];
  answer?.();
  assert.deepEqual(await Promise.all(pending), [LOCAL, LOCAL]);
  assert.equal(queries, 1);
});

test("answers from the stale entry while refreshing it in the background", async () => {
  const clock = fakeClock();
  const pendingRefresh: ResolveCallback[] = [];
  let first = true;
  const lookup = createCachingLookup({
    ttlMs: 60_000,
    staleMs: 600_000,
    now: clock.now,
    resolve: (_hostname, _family, callback) => {
      if (first) {
        first = false;
        callback(null, LOCAL);
      } else {
        pendingRefresh.push(callback);
      }
    },
  });

  await lookupOnce(lookup, "backend");
  clock.advance(61_000);
  // The refresh has not answered yet, but the lookup does not wait for it.
  assert.deepEqual(await lookupOnce(lookup, "backend"), LOCAL);
  assert.equal(pendingRefresh.length, 1);

  const moved: LookupAddress[] = [{ address: "127.0.0.2", family: 4 }];
  pendingRefresh[0](null, moved);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(await lookupOnce(lookup, "backend"), moved);
});

test("keeps the stale answer when a DNS refresh fails", async () => {
  const clock = fakeClock();
  const lines: string[] = [];
  let failing = false;
  let queries = 0;
  const lookup = createCachingLookup({
    ttlMs: 60_000,
    staleMs: 600_000,
    now: clock.now,
    log: (line) => void lines.push(line),
    resolve: (_hostname, _family, callback) => {
      queries += 1;
      if (failing) callback(dnsError("EAI_AGAIN"), []);
      else callback(null, LOCAL);
    },
  });

  await lookupOnce(lookup, "backend");
  failing = true;
  clock.advance(120_000);
  assert.deepEqual(await lookupOnce(lookup, "backend"), LOCAL);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(queries, 2);
  assert.deepEqual(lines, [
    "[backend-dns] lookup backend failed: EAI_AGAIN getaddrinfo EAI_AGAIN backend; reusing the address resolved 120 s ago",
  ]);

  // Past the stale window the failure reaches the caller.
  clock.advance(600_000);
  await assert.rejects(lookupOnce(lookup, "backend"), { code: "EAI_AGAIN" });
});

test("a failed first lookup is not cached", async () => {
  let failing = true;
  const lookup = createCachingLookup({
    resolve: (_hostname, _family, callback) => {
      if (failing) callback(dnsError("ENOTFOUND"), []);
      else callback(null, LOCAL);
    },
  });

  await assert.rejects(lookupOnce(lookup, "backend"), { code: "ENOTFOUND" });
  failing = false;
  assert.deepEqual(await lookupOnce(lookup, "backend"), LOCAL);
});

test("forgetting a host resolves it again on the next connection", async () => {
  let queries = 0;
  const lookup = createCachingLookup({
    resolve: (_hostname, _family, callback) => {
      queries += 1;
      callback(null, LOCAL);
    },
  });

  await lookupOnce(lookup, "backend");
  lookup.forget("backend");
  await lookupOnce(lookup, "backend");
  assert.equal(queries, 2);
});

test("recognises connection failures that may come from an outdated address", () => {
  const failure = (code: string) => new TypeError("fetch failed", { cause: Object.assign(new Error(code), { code }) });
  assert.equal(isAddressFailure(failure("ECONNREFUSED")), true);
  assert.equal(isAddressFailure(failure("EHOSTUNREACH")), true);
  assert.equal(isAddressFailure(failure("UND_ERR_CONNECT_TIMEOUT")), true);
  assert.equal(isAddressFailure(failure("ECONNRESET")), false);
  assert.equal(isAddressFailure(new DOMException("Backend response timed out", "TimeoutError")), false);
});

test("keeps idle connections for 30 s, below the backend's 75 s keep-alive", () => {
  assert.equal(BACKEND_KEEP_ALIVE_TIMEOUT_MS, 30_000);
});

async function startBackend(t: { after(fn: () => Promise<unknown>): void }): Promise<{ port: number; connections: () => number }> {
  let connections = 0;
  const server: Server = createServer((_request, response) => {
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end('{"ok":true}');
  });
  server.on("connection", () => void (connections += 1));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  return { port: (server.address() as AddressInfo).port, connections: () => connections };
}

test("repeated backend requests reuse one connection and one DNS lookup", async (t) => {
  const { port, connections } = await startBackend(t);

  let queries = 0;
  const lookup = createCachingLookup({
    resolve: (hostname, _family, callback) => {
      queries += 1;
      assert.equal(hostname, "backend.test");
      callback(null, LOCAL);
    },
  });
  const dispatcher = createBackendDispatcher(lookup);
  t.after(() => dispatcher.close());

  for (let index = 0; index < 5; index += 1) {
    const response = await fetch(`http://backend.test:${port}/api/me`, { dispatcher } as RequestInit);
    assert.deepEqual(await response.json(), { ok: true });
    await new Promise((resolve) => setTimeout(resolve, 20));
  }

  assert.equal(connections(), 1);
  assert.equal(queries, 1);
});

test("a new connection after a failed DNS refresh uses the stale address", async (t) => {
  const { port, connections } = await startBackend(t);
  const clock = fakeClock();
  let failing = false;
  const lookup = createCachingLookup({
    now: clock.now,
    log: () => undefined,
    resolve: (_hostname, _family, callback) => {
      if (failing) callback(dnsError("EAI_AGAIN"), []);
      else callback(null, LOCAL);
    },
  });
  const first = createBackendDispatcher(lookup);
  const second = createBackendDispatcher(lookup);
  t.after(() => Promise.all([first.close(), second.close()]));
  const viaPool = (dispatcher: typeof first) => (input: string, init: RequestInit) =>
    fetch(input, { ...init, dispatcher } as RequestInit);

  const url = `http://backend.test:${port}/api/me`;
  assert.equal((await requestBackend(url, {}, { fetchImpl: viaPool(first) })).status, 200);
  failing = true;
  clock.advance(120_000);
  // A second pool has no idle connection, so it connects and looks up again.
  const response = await requestBackend(url, {}, {
    fetchImpl: viaPool(second),
    log: (line) => assert.fail(`unexpected backend failure: ${line}`),
  });
  assert.equal(response.status, 200);
  await response.arrayBuffer();
  assert.equal(connections(), 2);
});
