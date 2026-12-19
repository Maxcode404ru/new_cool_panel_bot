// Shared undici dispatcher for server-side requests to the backend: keeps idle
// connections open and caches DNS answers for the backend host, so an SSR
// request neither reconnects nor resolves DNS each time. A lost DNS query
// (musl retries after 2.5 s) or a failed resolver then no longer adds seconds
// to a page or ends in `EAI_AGAIN` and the `/503` flow.

import { lookup as dnsLookup, type LookupAddress, type LookupOptions } from "node:dns";
import { Agent } from "undici";

// Below backend nginx client keep-alive (75 s) and Uvicorn keep-alive (75 s),
// so the server never closes a connection the frontend is about to reuse.
export const BACKEND_KEEP_ALIVE_TIMEOUT_MS = 30_000;
export const BACKEND_DNS_TTL_MS = 60_000;
// An answer older than the TTL is still used while a refresh runs in the
// background, and within this window also when the refresh fails.
export const BACKEND_DNS_STALE_MS = 10 * 60_000;

// Connection failures that may mean the cached address is no longer valid.
const ADDRESS_FAILURE_CODES = new Set([
  "ECONNREFUSED",
  "EHOSTUNREACH",
  "ENETUNREACH",
  "ETIMEDOUT",
  "UND_ERR_CONNECT_TIMEOUT",
]);

type ResolveCallback = (error: NodeJS.ErrnoException | null, addresses: LookupAddress[]) => void;
type Resolve = (hostname: string, family: number, callback: ResolveCallback) => void;

type LookupCallback = (
  error: NodeJS.ErrnoException | null,
  address: string | LookupAddress[],
  family?: number,
) => void;

export type CachingLookup = ((hostname: string, options: LookupOptions | number | undefined, callback: LookupCallback) => void) & {
  forget(hostname: string): void;
};

interface CacheEntry {
  addresses: LookupAddress[];
  resolvedAt: number;
  refreshing?: Promise<LookupAddress[]>;
}

const systemResolve: Resolve = (hostname, family, callback) => {
  dnsLookup(hostname, { all: true, family }, callback);
};

function familyOf(options: LookupOptions | number | undefined): number {
  const family = typeof options === "number" ? options : options?.family;
  if (family === "IPv4") return 4;
  if (family === "IPv6") return 6;
  return typeof family === "number" ? family : 0;
}

function errorText(error: unknown): string {
  const { code, message } = (error ?? {}) as { code?: unknown; message?: unknown };
  return [code, message].filter((part) => typeof part === "string" && part).join(" ") || "unknown error";
}

/**
 * `dns.lookup`-compatible function for `net.connect` with a per-host cache:
 * fresh answers for `ttlMs`, then stale-while-revalidate up to `staleMs`
 * (a failed refresh keeps the old answer). Concurrent lookups share one query.
 */
export function createCachingLookup(options: {
  ttlMs?: number;
  staleMs?: number;
  resolve?: Resolve;
  now?: () => number;
  log?: (line: string) => void;
} = {}): CachingLookup {
  const ttlMs = options.ttlMs ?? BACKEND_DNS_TTL_MS;
  const staleMs = options.staleMs ?? BACKEND_DNS_STALE_MS;
  const resolve = options.resolve ?? systemResolve;
  const now = options.now ?? (() => Date.now());
  const log = options.log ?? ((line) => console.warn(line));
  const cache = new Map<string, CacheEntry>();

  function query(key: string, hostname: string, family: number): Promise<LookupAddress[]> {
    const pending = cache.get(key)?.refreshing;
    if (pending) return pending;

    let answer: ResolveCallback = () => {};
    const refreshing = new Promise<LookupAddress[]>((resolveAddresses, reject) => {
      answer = (error, addresses) => {
        if (!error && addresses.length > 0) {
          cache.set(key, { addresses, resolvedAt: now() });
          resolveAddresses(addresses);
          return;
        }
        const failure = error ?? Object.assign(new Error(`no addresses for ${hostname}`), { code: "ENOTFOUND" });
        const current = cache.get(key);
        if (current && current.addresses.length > 0 && now() - current.resolvedAt <= staleMs) {
          current.refreshing = undefined;
          const ageSeconds = Math.round((now() - current.resolvedAt) / 1000);
          log(`[backend-dns] lookup ${hostname} failed: ${errorText(failure)}; reusing the address resolved ${ageSeconds} s ago`);
          resolveAddresses(current.addresses);
          return;
        }
        // A failed first lookup leaves nothing cached.
        if (current?.addresses.length === 0) cache.delete(key);
        else if (current) current.refreshing = undefined;
        reject(failure);
      };
    });
    // Registered before querying, so a resolver that answers synchronously
    // still finds the entry.
    const entry = cache.get(key);
    if (entry) entry.refreshing = refreshing;
    else cache.set(key, { addresses: [], resolvedAt: -Infinity, refreshing });
    resolve(hostname, family, answer);
    return refreshing;
  }

  const lookup = ((hostname, lookupOptions, callback) => {
    const family = familyOf(lookupOptions);
    const all = typeof lookupOptions === "object" && lookupOptions?.all === true;
    const key = `${hostname}/${family}`;
    // Always answers asynchronously, like `dns.lookup`, which `net` expects.
    const reply = (addresses: LookupAddress[]) => process.nextTick(() => {
      if (all) callback(null, addresses);
      else callback(null, addresses[0].address, addresses[0].family);
    });

    const entry = cache.get(key);
    const age = entry && entry.addresses.length > 0 ? now() - entry.resolvedAt : Infinity;
    if (age <= ttlMs) {
      reply(entry!.addresses);
      return;
    }
    if (age <= staleMs) {
      reply(entry!.addresses);
      query(key, hostname, family).catch(() => {});
      return;
    }
    query(key, hostname, family).then(reply, (error: NodeJS.ErrnoException) => callback(error, all ? [] : ""));
  }) as CachingLookup;

  lookup.forget = (hostname) => {
    for (const key of cache.keys()) {
      if (key.startsWith(`${hostname}/`)) cache.delete(key);
    }
  };
  return lookup;
}

export function createBackendDispatcher(lookup: CachingLookup = createCachingLookup()): Agent {
  return new Agent({
    keepAliveTimeout: BACKEND_KEEP_ALIVE_TIMEOUT_MS,
    // Caps a longer `Keep-Alive: timeout=` hint from the server as well.
    keepAliveMaxTimeout: BACKEND_KEEP_ALIVE_TIMEOUT_MS,
    connect: { lookup },
  });
}

/** Whether a failed fetch may have used an outdated cached address. */
export function isAddressFailure(error: unknown): boolean {
  const cause = (error as { cause?: { code?: unknown } } | null)?.cause;
  return typeof cause?.code === "string" && ADDRESS_FAILURE_CODES.has(cause.code);
}

interface SharedBackendTransport {
  lookup: CachingLookup;
  dispatcher: Agent;
}

// Next.js may load this module in several server bundles; one process-wide
// pool keeps connection reuse and the DNS cache shared between them.
const SHARED_KEY = Symbol.for("twentur.backendTransport");

function sharedTransport(): SharedBackendTransport {
  const store = globalThis as typeof globalThis & { [SHARED_KEY]?: SharedBackendTransport };
  if (!store[SHARED_KEY]) {
    const lookup = createCachingLookup();
    store[SHARED_KEY] = { lookup, dispatcher: createBackendDispatcher(lookup) };
  }
  return store[SHARED_KEY];
}

/**
 * `fetch` for backend URLs through the shared dispatcher. After a connection
 * failure the cached address of that host is dropped, so the next attempt
 * (e.g. the GET retry in `requestBackend`) resolves DNS again — the backend
 * container may have been recreated with a new address.
 */
export async function fetchBackend(input: string, init: RequestInit): Promise<Response> {
  const { lookup, dispatcher } = sharedTransport();
  try {
    return await fetch(input, { ...init, dispatcher } as RequestInit);
  } catch (error) {
    if (isAddressFailure(error)) {
      try {
        lookup.forget(new URL(input).hostname);
      } catch {
        // Invalid URL: nothing was cached for it.
      }
    }
    throw error;
  }
}
