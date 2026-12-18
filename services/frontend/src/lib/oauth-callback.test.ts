import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { registerHooks } from "node:module";

type BrowserCookie = { name: string; value: string; expiresAt?: number };
type BrowserCookieStore = {
  get(name: string): { name: string; value: string } | undefined;
  getAll(): { name: string; value: string }[];
};
type Browser = { cookies: BrowserCookieStore; jar: BrowserCookie[] };
type Call = Record<string, unknown>;

const harness = {
  activeBrowser: null as Browser | null,
  externalInitCalls: [] as Call[],
  telegramInitCalls: [] as Call[],
  externalCallbackCalls: [] as Call[],
  telegramCallbackCalls: [] as Call[],
  referralCalls: [] as Call[],
  referralResult: { success: true, reason: "ok" },
  referralError: false,
  nextStates: [] as string[],
  nextStateIndex: 0,
  authorizationUrlOverrides: [] as string[],
  authorizationUrlOverrideIndex: 0,
  callbackResult: (_provider: string) => ({}),
};
(globalThis as typeof globalThis & { __oauthHarness?: typeof harness }).__oauthHarness = harness;

const mockModules: Record<string, string> = {
  "next/headers": `
    export async function cookies() {
      if (!globalThis.__oauthHarness.activeBrowser) throw new Error("No test browser selected");
      return globalThis.__oauthHarness.activeBrowser.cookies;
    }
  `,
  "@/lib/api": `
    export const EXTERNAL_AUTH_PROVIDERS = ["telegram", "google", "yandex", "discord", "github"];
    export class BackendError extends Error {
      constructor(status, message, detail) { super(message); this.status = status; this.detail = detail; }
    }
    export function isSessionResponse(result) { return Boolean(result && typeof result.access_token === "string"); }
    export async function externalLoginInit(provider, mode, opts) {
      const h = globalThis.__oauthHarness;
      h.externalInitCalls.push({ provider, mode, opts });
      if (h.authorizationUrlOverrideIndex < h.authorizationUrlOverrides.length) {
        return { authorization_url: h.authorizationUrlOverrides[h.authorizationUrlOverrideIndex++] };
      }
      const state = h.nextStates[h.nextStateIndex++];
      return { authorization_url: "https://provider.invalid/authorize?state=" + encodeURIComponent(state) };
    }
    export async function telegramLoginInit(trustDevice, opts) {
      const h = globalThis.__oauthHarness;
      h.telegramInitCalls.push({ trustDevice, opts });
      if (h.authorizationUrlOverrideIndex < h.authorizationUrlOverrides.length) {
        return { authorization_url: h.authorizationUrlOverrides[h.authorizationUrlOverrideIndex++] };
      }
      const state = h.nextStates[h.nextStateIndex++];
      return { authorization_url: "https://provider.invalid/authorize?state=" + encodeURIComponent(state) };
    }
    export async function externalLoginCallback(provider, code, state) {
      const h = globalThis.__oauthHarness;
      h.externalCallbackCalls.push({ provider, code, state });
      const result = h.callbackResult(provider);
      if (result && result.__backendError) throw new BackendError(result.status, "Mock callback failure", result.detail);
      return result;
    }
    export async function telegramLoginCallback(code, state) {
      const h = globalThis.__oauthHarness;
      h.telegramCallbackCalls.push({ code, state });
      const result = h.callbackResult("telegram");
      if (result && result.__backendError) throw new BackendError(result.status, "Mock callback failure", result.detail);
      return result;
    }
    export async function bindReferral(token, refCode) {
      const h = globalThis.__oauthHarness;
      h.referralCalls.push({ token, refCode });
      if (h.referralError) throw new Error("transient referral failure");
      return h.referralResult;
    }
  `,
  "@/lib/request": `
    export function getPublicOrigin(request) { return new URL(request.url).origin; }
  `,
  "@/lib/auth-guard": `export function parseBannedDetail() { return null; }`,
  "@/lib/turnstile-error-response": `export function turnstileErrorResponse() { return null; }`,
};

const actualModules: Record<string, string> = {
  "@/lib/session": new URL("./session.ts", import.meta.url).href,
  "@/lib/campaign-attribution": new URL("./campaign-attribution.ts", import.meta.url).href,
  "@/lib/return-path": new URL("./return-path.ts", import.meta.url).href,
  "@/lib/referral": new URL("./referral.ts", import.meta.url).href,
  "@/lib/merge-challenge": new URL("./merge-challenge.ts", import.meta.url).href,
};

registerHooks({
  resolve(specifier, context, nextResolve) {
    const source = mockModules[specifier];
    if (source) {
      return {
        url: `data:text/javascript,${encodeURIComponent(source)}`,
        shortCircuit: true,
      };
    }
    const actualModule = actualModules[specifier];
    if (actualModule) return { url: actualModule, shortCircuit: true };
    if (specifier === "next/server") return nextResolve("next/server.js", context);
    if (specifier.startsWith("@/lib/")) {
      return { url: new URL(`./${specifier.slice("@/lib/".length)}.ts`, import.meta.url).href, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

Reflect.set(process.env, "NODE_ENV", "production");
process.env.JWT_SECRET = "oauth-browser-binding-test-secret";

const { SignJWT } = await import("jose");
async function signSession(subject: string): Promise<string> {
  return new SignJWT({ permissions: [] })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(subject)
    .setIssuedAt()
    .setExpirationTime("1h")
    .sign(new TextEncoder().encode(process.env.JWT_SECRET));
}
const TEST_SESSION_TOKEN = await signSession("new-user");
const ACCOUNT_A_TOKEN = await signSession("account-A");
const ACCOUNT_B_TOKEN = await signSession("account-B");

const externalInitRoute = await import("../app/api/auth/[provider]/login/route.ts");
const telegramInitRoute = await import("../app/api/auth/telegram/login/route.ts");
const externalCallbackRoute = await import("../app/api/auth/[provider]/callback/route.ts");
const telegramCallbackRoute = await import("../app/api/auth/telegram/callback/route.ts");

const externalProviders = ["google", "yandex", "discord", "github"] as const;
const testOrigin = "https://frontend.example";

function freshBrowser(initial: BrowserCookie[] = []): Browser {
  const browser = { cookies: undefined as unknown as BrowserCookieStore, jar: initial.map((cookie) => ({ ...cookie })) };
  browser.cookies = {
    get(name) {
      const value = cookieValue(browser, name);
      return value === undefined ? undefined : { name, value };
    },
    getAll() {
      const now = Date.now();
      return browser.jar
        .filter((cookie) => cookie.expiresAt === undefined || cookie.expiresAt > now)
        .map(({ name, value }) => ({ name, value }));
    },
  };
  return browser;
}

function resetHarness(states: string[], authorizationUrlOverrides: string[] = []) {
  harness.activeBrowser = null;
  harness.externalInitCalls.length = 0;
  harness.telegramInitCalls.length = 0;
  harness.externalCallbackCalls.length = 0;
  harness.telegramCallbackCalls.length = 0;
  harness.referralCalls.length = 0;
  harness.referralResult = { success: true, reason: "ok" };
  harness.referralError = false;
  harness.nextStates = [...states];
  harness.nextStateIndex = 0;
  harness.authorizationUrlOverrides = [...authorizationUrlOverrides];
  harness.authorizationUrlOverrideIndex = 0;
  harness.callbackResult = () => ({
    access_token: TEST_SESSION_TOKEN,
    token_type: "bearer",
    user_id: 7,
    telegram_id: null,
    is_admin: false,
    username: null,
    first_name: null,
  });
}

async function inBrowser<T>(browser: Browser, action: () => Promise<T>): Promise<T> {
  harness.activeBrowser = browser;
  try {
    return await action();
  } finally {
    harness.activeBrowser = null;
  }
}

function getSetCookieLines(response: Response): string[] {
  const headers = response.headers as Headers & { getSetCookie?: () => string[] };
  if (headers.getSetCookie) return headers.getSetCookie();
  const line = headers.get("set-cookie");
  return line ? line.split(/, (?=[^;,]+=)/) : [];
}

function setCookieParts(line: string): { name: string; value: string; attributes: string[] } {
  const [pair, ...attributes] = line.split(";");
  const separator = pair.indexOf("=");
  return {
    name: pair.slice(0, separator),
    value: pair.slice(separator + 1),
    attributes: attributes.map((attribute) => attribute.trim().toLowerCase()),
  };
}

function applyResponseCookies(browser: Browser, response: Response) {
  const now = Date.now();
  for (const line of getSetCookieLines(response)) {
    const cookie = setCookieParts(line);
    const maxAgeAttribute = cookie.attributes.find((attribute) => attribute.startsWith("max-age="));
    const maxAge = maxAgeAttribute ? Number(maxAgeAttribute.slice("max-age=".length)) : undefined;
    browser.jar = browser.jar.filter((item) => item.name !== cookie.name);
    if (maxAge !== undefined && maxAge <= 0) continue;
    browser.jar.push({
      name: cookie.name,
      value: cookie.value,
      ...(maxAge !== undefined ? { expiresAt: now + maxAge * 1000 } : {}),
    });
  }
}

function cookieValue(browser: Browser, name: string): string | undefined {
  const now = Date.now();
  return browser.jar.find((cookie) => cookie.name === name && (cookie.expiresAt === undefined || cookie.expiresAt > now))?.value;
}

async function startExternal(provider: string, browser: Browser, query = "", applyCookies = true, consent = true) {
  const response = await inBrowser(browser, () => externalInitRoute.GET(
    new Request(`${testOrigin}/api/auth/${provider}/login${withConsent(query, consent)}`),
    { params: Promise.resolve({ provider }) },
  ));
  if (applyCookies) applyResponseCookies(browser, response);
  return { response, body: await response.json() as { authorization_url?: string } };
}

async function startTelegram(browser: Browser, query = "", consent = true) {
  const response = await inBrowser(browser, () => telegramInitRoute.GET(
    new Request(`${testOrigin}/api/auth/telegram/login${withConsent(query, consent)}`),
  ));
  applyResponseCookies(browser, response);
  return { response, body: await response.json() as { authorization_url?: string } };
}

function withConsent(query: string, consent = true): string {
  if (!consent) return query;
  const params = new URLSearchParams(query.replace(/^\?/, ""));
  params.set("terms_accepted", "true");
  return `?${params.toString()}`;
}

async function externalCallback(provider: string, browser: Browser, query: string) {
  return inBrowser(browser, () => externalCallbackRoute.GET(
    new Request(`${testOrigin}/api/auth/${provider}/callback?${query}`),
    { params: Promise.resolve({ provider }) },
  ));
}

async function telegramCallback(browser: Browser, query: string) {
  return inBrowser(browser, () => telegramCallbackRoute.GET(
    new Request(`${testOrigin}/api/auth/telegram/callback?${query}`),
  ));
}

function stateFrom(body: { authorization_url?: string }): string {
  assert.ok(body.authorization_url);
  return new URL(body.authorization_url).searchParams.get("state") ?? "";
}

function oauthCookie(browser: Browser, state: string): BrowserCookie | undefined {
  return browser.jar.find((cookie) => cookie.name.includes("ttx_oauth_") && cookie.value && cookieValue(browser, cookie.name) !== undefined && cookie.name === cookieNameFor(state));
}

function cookieNameFor(state: string): string {
  const digest = createHash("sha256").update(state).digest("base64url");
  return `__Host-ttx_oauth_${digest}`;
}

function mutateCookiePayloadWithoutResigning(cookie: BrowserCookie, mutate: (payload: Record<string, unknown>) => void) {
  const [encodedPayload, signature] = cookie.value.split(".");
  assert.ok(encodedPayload && signature);
  const payload = JSON.parse(Buffer.from(encodedPayload, "base64url").toString("utf8")) as Record<string, unknown>;
  mutate(payload);
  cookie.value = `${Buffer.from(JSON.stringify(payload)).toString("base64url")}.${signature}`;
}

function assertBindingCookie(response: Response, state: string) {
  const line = getSetCookieLines(response).find((candidate) => candidate.startsWith("__Host-ttx_oauth_"));
  assert.ok(line, "the init response should set a host-only binding cookie");
  const cookie = setCookieParts(line);
  assert.ok(cookie.name.startsWith("__Host-ttx_oauth_"));
  assert.ok(cookie.attributes.includes("httponly"));
  assert.ok(cookie.attributes.includes("secure"));
  assert.ok(cookie.attributes.includes("samesite=lax"));
  assert.ok(cookie.attributes.includes("path=/"));
  assert.ok(cookie.attributes.some((attribute) => /^max-age=\d+$/.test(attribute)));
  const maxAge = Number(cookie.attributes.find((attribute) => attribute.startsWith("max-age="))?.slice(8));
  assert.ok(maxAge > 0 && maxAge <= 600);
  assert.equal(cookie.attributes.some((attribute) => attribute.startsWith("domain=")), false);
  assert.equal(cookie.value.includes(state), false, "the raw state must not be stored in the cookie value");
}

function cookieHas(response: Response, name: string): boolean {
  return getSetCookieLines(response).some((line) => setCookieParts(line).name === name && !/max-age=0/i.test(line));
}

function cookieCleared(response: Response, name: string): boolean {
  return getSetCookieLines(response).some((line) => {
    const cookie = setCookieParts(line);
    return cookie.name === name && cookie.value === "" && cookie.attributes.some((attribute) => attribute === "max-age=0" || attribute.startsWith("expires="));
  });
}

function queryFor(code: string, state: string): string {
  return new URLSearchParams({ code, state }).toString();
}

test("requires explicit consent before authorization init and leaves the referral cookie untouched", async () => {
  for (const provider of ["telegram", "google"] as const) {
    resetHarness([`state-consent-${provider}`]);
    const browser = freshBrowser([
      { name: "ttx_campaign", value: "spring-campaign" },
      { name: "ttx_ref", value: "ABCD1234" },
    ]);
    const started = provider === "telegram"
      ? await startTelegram(browser, "", false)
      : await startExternal(provider, browser, "", true, false);
    assert.equal(started.response.status, 400);
    assert.deepEqual(started.body, { error: "terms_required" });
    assert.equal(harness.telegramInitCalls.length + harness.externalInitCalls.length, 0);
    assert.equal(getSetCookieLines(started.response).some((line) => line.startsWith("__Host-ttx_oauth_")), false);
    assert.equal(cookieValue(browser, "ttx_ref"), "ABCD1234");
  }
});

test("consumes the referral cookie only for final bind outcomes and keeps it after a transient failure", async () => {
  for (const reason of ["ok", "empty", "already_bound", "topup_locked", "not_found", "self_referral"] as const) {
    resetHarness([`state-referral-${reason}`]);
    const browser = freshBrowser([{ name: "ttx_ref", value: "ABCD1234" }]);
    await startExternal("google", browser);
    harness.referralResult = { success: reason === "ok", reason };
    const callback = await externalCallback("google", browser, queryFor("mock-code", `state-referral-${reason}`));
    assert.equal(cookieCleared(callback, "ttx_ref"), true, `${reason} is a final outcome`);
    assert.deepEqual(harness.referralCalls, [{ token: TEST_SESSION_TOKEN, refCode: "ABCD1234" }]);
  }

  resetHarness(["state-referral-transient"]);
  const browser = freshBrowser([{ name: "ttx_ref", value: "ABCD1234" }]);
  await startExternal("google", browser);
  harness.referralError = true;
  const callback = await externalCallback("google", browser, queryFor("mock-code", "state-referral-transient"));
  assert.equal(cookieCleared(callback, "ttx_ref"), false, "a transient failure must keep the cookie for retry");
  assert.deepEqual(harness.referralCalls, [{ token: TEST_SESSION_TOKEN, refCode: "ABCD1234" }]);
});

test("binds Telegram and every external provider to their initiating browser and consumes each binding once", async () => {
  for (const provider of [...externalProviders, "telegram"] as const) {
    const state = `state-${provider}-session`;
    resetHarness([state]);
    const browser = freshBrowser([
      { name: "ttx_campaign", value: "spring-campaign" },
      { name: "ttx_ref", value: "ABCD1234" },
    ]);

    const query = provider === "telegram"
      ? "?trust_device=true"
      : "?return_path=%2Fpricing%3Fplan%3Dannual";
    const started = provider === "telegram"
      ? await startTelegram(browser, query)
      : await startExternal(provider, browser, query);
    assert.equal(started.response.status, 200);
    assert.equal(stateFrom(started.body), state);
    assertBindingCookie(started.response, state);
    assert.ok(oauthCookie(browser, state));

    if (provider === "telegram") {
      assert.equal(harness.telegramInitCalls[0]?.trustDevice, true);
      assert.deepEqual(harness.telegramInitCalls[0]?.opts, {
        mode: "login",
        token: undefined,
        campaignLabel: "spring-campaign",
        termsAccepted: true,
      });
    } else {
      assert.deepEqual(harness.externalInitCalls[0], {
        provider,
        mode: "login",
        opts: {
          token: undefined,
          returnPath: "/pricing?plan=annual",
          campaignLabel: "spring-campaign",
          termsAccepted: true,
        },
      });
    }

    const callback = provider === "telegram"
      ? await telegramCallback(browser, queryFor("mock-code", state))
      : await externalCallback(provider, browser, queryFor("mock-code", state));
    assert.equal(callback.status, 307);
    const callbackUrl = new URL(callback.headers.get("location")!);
    if (provider === "telegram") {
      assert.equal(callbackUrl.pathname, "/dashboard");
    } else {
      assert.equal(callbackUrl.pathname, "/pricing");
      assert.equal(callbackUrl.searchParams.get("plan"), "annual");
    }
    assert.equal(provider === "telegram" ? harness.telegramCallbackCalls.length : harness.externalCallbackCalls.length, 1);
    assert.ok(cookieHas(callback, "ttx_session"));
    assert.equal(cookieCleared(callback, "ttx_campaign"), true);
    assert.equal(cookieCleared(callback, "ttx_ref"), true);
    applyResponseCookies(browser, callback);
    assert.equal(oauthCookie(browser, state), undefined);
    assert.deepEqual(harness.referralCalls, [{ token: TEST_SESSION_TOKEN, refCode: "ABCD1234" }]);

    const replay = provider === "telegram"
      ? await telegramCallback(browser, queryFor("mock-code", state))
      : await externalCallback(provider, browser, queryFor("mock-code", state));
    assert.equal(provider === "telegram" ? harness.telegramCallbackCalls.length : harness.externalCallbackCalls.length, 1);
    assert.equal(cookieHas(replay, "ttx_session"), false);
    const replayUrl = new URL(replay.headers.get("location")!);
    assert.equal(replayUrl.searchParams.get("error") ?? replayUrl.searchParams.get("integration_error"), "generic");
  }
});

test("rejects callbacks moved to a second browser before exchange and leaves a valid link for its owner", async () => {
  for (const provider of ["google", "telegram"] as const) {
    const state = `state-link-${provider}`;
    resetHarness([state]);
    const browserA = freshBrowser([{ name: "ttx_session", value: ACCOUNT_A_TOKEN }]);
    const browserB = freshBrowser([{ name: "ttx_session", value: ACCOUNT_B_TOKEN }]);
    const started = provider === "telegram"
      ? await startTelegram(browserA, "?mode=link")
      : await startExternal(provider, browserA, "?mode=link&return_path=%2Fprofile");
    assert.equal(started.response.status, 200);

    if (provider === "telegram") {
      assert.deepEqual(harness.telegramInitCalls[0]?.opts, { mode: "link", token: ACCOUNT_A_TOKEN, campaignLabel: undefined });
    } else {
      assert.deepEqual(harness.externalInitCalls[0], {
        provider,
        mode: "link",
        opts: { token: ACCOUNT_A_TOKEN, returnPath: "/profile", campaignLabel: undefined },
      });
    }

    harness.callbackResult = () => ({ result: "merge_confirmation_required", challenge_token: "merge-challenge" });
    const stolen = provider === "telegram"
      ? await telegramCallback(browserB, queryFor("mock-link-code", state))
      : await externalCallback(provider, browserB, queryFor("mock-link-code", state));
    assert.equal(harness.telegramCallbackCalls.length + harness.externalCallbackCalls.length, 0);
    assert.equal(cookieHas(stolen, "ttx_session"), false);
    assert.equal(cookieHas(stolen, "ttx_merge_challenge"), false);
    assert.equal(new URL(stolen.headers.get("location")!).searchParams.get("integration_error"), "generic");
    assert.equal(harness.referralCalls.length, 0);

    const owner = provider === "telegram"
      ? await telegramCallback(browserA, queryFor("mock-link-code", state))
      : await externalCallback(provider, browserA, queryFor("mock-link-code", state));
    assert.equal(harness.telegramCallbackCalls.length + harness.externalCallbackCalls.length, 1);
    assert.equal(cookieHas(owner, "ttx_session"), false);
    assert.ok(cookieHas(owner, "ttx_merge_challenge"));
    assert.equal(new URL(owner.headers.get("location")!).searchParams.get("merge_pending"), "1");
  }
});

test("a successful non-merge link redirects to the profile without creating a browser session", async () => {
  resetHarness(["state-linked-result"]);
  const browser = freshBrowser([{ name: "ttx_session", value: ACCOUNT_A_TOKEN }]);
  await startExternal("google", browser, "?mode=link");
  harness.callbackResult = () => ({ result: "linked", challenge_token: null });

  const response = await externalCallback("google", browser, queryFor("mock-link-code", "state-linked-result"));
  assert.equal(harness.externalCallbackCalls.length, 1);
  assert.equal(new URL(response.headers.get("location")!).searchParams.get("linked"), "google");
  assert.equal(cookieHas(response, "ttx_session"), false);
  assert.equal(cookieHas(response, "ttx_merge_challenge"), false);
});

test("rejects missing, mismatched, expired, tampered, duplicate, and wrong-provider callback bindings before exchange", async () => {
  const originalNow = Date.now;
  try {
    for (const provider of ["google", "telegram"] as const) {
      const failures = provider === "telegram"
        ? ["missing", "mismatch", "expired", "tampered", "provider-tampered", "mode-tampered", "expiry-tampered", "expired-signed", "duplicate-state", "duplicate-code"] as const
        : ["missing", "mismatch", "expired", "tampered", "provider-tampered", "mode-tampered", "expiry-tampered", "expired-signed", "duplicate-state", "duplicate-code", "wrong-provider"] as const;
      for (const failure of failures) {
        const firstState = `state-${provider}-${failure}`;
        const alternateState = `other-${provider}-${failure}`;
        resetHarness([firstState]);
        const browser = freshBrowser();
        const started = provider === "telegram"
          ? await startTelegram(browser)
          : await startExternal(provider, browser);
        const state = stateFrom(started.body);
        let query = queryFor("mock-code", state);
        let callbackBrowser = browser;
        let callbackProvider: string = provider;

        if (failure === "missing") callbackBrowser = freshBrowser();
        if (failure === "mismatch") {
          const binding = oauthCookie(browser, state);
          assert.ok(binding);
          binding.name = cookieNameFor(alternateState);
          query = queryFor("mock-code", alternateState);
        }
        if (failure === "expired") {
          Date.now = () => originalNow() + 601_000;
        }
        if (failure === "expired-signed") {
          const binding = oauthCookie(browser, state);
          assert.ok(binding);
          binding.expiresAt = undefined;
          Date.now = () => originalNow() + 601_000;
        }
        if (failure === "tampered") {
          const binding = oauthCookie(browser, state);
          assert.ok(binding);
          binding.value += ".tampered";
        }
        if (failure === "provider-tampered" || failure === "mode-tampered" || failure === "expiry-tampered") {
          const binding = oauthCookie(browser, state);
          assert.ok(binding);
          mutateCookiePayloadWithoutResigning(binding, (payload) => {
            if (failure === "provider-tampered") payload.provider = provider === "telegram" ? "google" : "github";
            if (failure === "mode-tampered") payload.mode = "link";
            if (failure === "expiry-tampered") payload.expiresAt = Math.floor(originalNow() / 1000) + 300;
          });
        }
        if (failure === "duplicate-state") query += `&state=${encodeURIComponent(state)}`;
        if (failure === "duplicate-code") query += "&code=second-code";
        if (failure === "wrong-provider") callbackProvider = "github";

        const result = provider === "telegram"
          ? await telegramCallback(callbackBrowser, query)
          : await externalCallback(callbackProvider, callbackBrowser, query);
        assert.equal(harness.telegramCallbackCalls.length + harness.externalCallbackCalls.length, 0, `${failure} must be rejected before exchange`);
        assert.equal(cookieHas(result, "ttx_session"), false);
        assert.equal(cookieHas(result, "ttx_merge_challenge"), false);
        assert.equal(new URL(result.headers.get("location")!).searchParams.get("error"), "generic");
        Date.now = originalNow;
      }
    }

    resetHarness(["state-wrong-provider"]);
    const browser = freshBrowser();
    await startExternal("google", browser);
    const wrongProvider = await externalCallback("github", browser, queryFor("mock-code", "state-wrong-provider"));
    assert.equal(harness.externalCallbackCalls.length, 0);
    assert.equal(cookieHas(wrongProvider, "ttx_session"), false);
    assert.equal(new URL(wrongProvider.headers.get("location")!).searchParams.get("error"), "generic");
  } finally {
    Date.now = originalNow;
  }
});

test("keeps parallel flows independent and rejects a duplicate-state authorization URL", async () => {
  resetHarness(["state-google-parallel-one", "state-google-parallel-two", "state-telegram-parallel"]);
  const browser = freshBrowser();
  const external = await startExternal("google", browser);
  const externalAgain = await startExternal("google", browser);
  const telegram = await startTelegram(browser);
  assert.ok(oauthCookie(browser, "state-google-parallel-one"));
  assert.ok(oauthCookie(browser, "state-google-parallel-two"));
  assert.ok(oauthCookie(browser, "state-telegram-parallel"));

  const first = await externalCallback("google", browser, queryFor("mock-code", "state-google-parallel-one"));
  applyResponseCookies(browser, first);
  assert.equal(harness.externalCallbackCalls.length, 1);
  assert.ok(oauthCookie(browser, "state-google-parallel-two"));
  assert.ok(oauthCookie(browser, "state-telegram-parallel"));
  const secondExternal = await externalCallback("google", browser, queryFor("mock-code", "state-google-parallel-two"));
  applyResponseCookies(browser, secondExternal);
  assert.equal(harness.externalCallbackCalls.length, 2);
  const second = await telegramCallback(browser, queryFor("mock-code", "state-telegram-parallel"));
  assert.equal(harness.telegramCallbackCalls.length, 1);
  assert.equal(harness.externalCallbackCalls.length, 2);

  resetHarness([], ["https://provider.invalid/authorize?state=one&state=two"]);
  const invalidBrowser = freshBrowser();
  const invalidResponse = await inBrowser(invalidBrowser, async () => {
    return externalInitRoute.GET(
      new Request(`${testOrigin}/api/auth/google/login?terms_accepted=true`),
      { params: Promise.resolve({ provider: "google" }) },
    );
  });
  assert.equal(invalidResponse.status, 502);
  assert.equal(getSetCookieLines(invalidResponse).some((line) => line.startsWith("__Host-ttx_oauth_")), false);
  assert.equal(external.response.status, 200);
  assert.equal(externalAgain.response.status, 200);
  assert.equal(telegram.response.status, 200);
});

test("allows up to five active bindings, blocks a sixth before initialization, and consumes bindings after backend errors", async () => {
  const states = Array.from({ length: 6 }, (_, index) => `state-capacity-${index + 1}`);
  resetHarness(states);
  const browser = freshBrowser();
  for (let index = 0; index < 5; index++) {
    const started = await startExternal("google", browser);
    assert.equal(started.response.status, 200);
  }
  const blocked = await startExternal("google", browser);
  assert.equal(blocked.response.status, 409);
  assert.equal(harness.externalInitCalls.length, 5);

  resetHarness(["state-error-consumes-binding"]);
  const errorBrowser = freshBrowser();
  await startExternal("google", errorBrowser);
  harness.callbackResult = () => ({ __backendError: true, status: 401, detail: "expired" });
  const failed = await externalCallback("google", errorBrowser, queryFor("mock-code", "state-error-consumes-binding"));
  assert.equal(new URL(failed.headers.get("location")!).searchParams.get("error"), "expired");
  assert.equal(harness.externalCallbackCalls.length, 1);
  applyResponseCookies(errorBrowser, failed);
  assert.equal(oauthCookie(errorBrowser, "state-error-consumes-binding"), undefined);
  const replay = await externalCallback("google", errorBrowser, queryFor("mock-code", "state-error-consumes-binding"));
  assert.equal(harness.externalCallbackCalls.length, 1);
  assert.equal(cookieHas(replay, "ttx_session"), false);
});

test("rejects Telegram and external callbacks with a binding from the other provider route", async () => {
  resetHarness(["state-from-telegram"]);
  const telegramBrowser = freshBrowser();
  await startTelegram(telegramBrowser);
  const externalAttempt = await externalCallback("google", telegramBrowser, queryFor("mock-code", "state-from-telegram"));
  assert.equal(harness.externalCallbackCalls.length + harness.telegramCallbackCalls.length, 0);
  assert.equal(cookieHas(externalAttempt, "ttx_session"), false);
  assert.equal(cookieHas(externalAttempt, "ttx_merge_challenge"), false);
  assert.equal(new URL(externalAttempt.headers.get("location")!).searchParams.get("error"), "generic");

  resetHarness(["state-from-external"]);
  const externalBrowser = freshBrowser();
  await startExternal("google", externalBrowser);
  const telegramAttempt = await telegramCallback(externalBrowser, queryFor("mock-code", "state-from-external"));
  assert.equal(harness.externalCallbackCalls.length + harness.telegramCallbackCalls.length, 0);
  assert.equal(cookieHas(telegramAttempt, "ttx_session"), false);
  assert.equal(cookieHas(telegramAttempt, "ttx_merge_challenge"), false);
  assert.equal(new URL(telegramAttempt.headers.get("location")!).searchParams.get("error"), "generic");
});

test("supports parallel initialization snapshots before the browser receives any Set-Cookie response", async () => {
  const states = Array.from({ length: 6 }, (_, index) => `state-simultaneous-${index + 1}`);
  resetHarness(states);
  const browser = freshBrowser();
  const starts = [];
  for (let index = 0; index < states.length; index++) {
    starts.push(await startExternal("google", browser, "", false));
  }

  assert.equal(harness.externalInitCalls.length, states.length);
  for (const started of starts) applyResponseCookies(browser, started.response);
  for (const state of states) assert.ok(oauthCookie(browser, state));

  for (const state of states) {
    const response = await externalCallback("google", browser, queryFor("mock-code", state));
    assert.equal(new URL(response.headers.get("location")!).pathname, "/dashboard");
    applyResponseCookies(browser, response);
  }
  assert.equal(harness.externalCallbackCalls.length, states.length);
});

test("preserves internal next through Telegram and external OAuth login callbacks", async () => {
  const nextPath = "/subscription/manage?plan_id=10&period_id=102";
  for (const provider of ["telegram", "google"] as const) {
    const state = `state-next-${provider}`;
    resetHarness([state]);
    const browser = freshBrowser();
    const query = `?return_path=${encodeURIComponent(nextPath)}`;
    const started = provider === "telegram"
      ? await startTelegram(browser, query)
      : await startExternal(provider, browser, query);
    assert.equal(started.response.status, 200);
    if (provider === "telegram") {
      const opts = harness.telegramInitCalls[0]?.opts as { returnPath?: string } | undefined;
      assert.equal(opts?.returnPath, nextPath);
    } else {
      const opts = harness.externalInitCalls[0]?.opts as { returnPath?: string } | undefined;
      assert.equal(opts?.returnPath, nextPath);
    }

    const callback = provider === "telegram"
      ? await telegramCallback(browser, queryFor("mock-code", state))
      : await externalCallback(provider, browser, queryFor("mock-code", state));
    const location = new URL(callback.headers.get("location")!);
    assert.equal(location.pathname, "/subscription/manage");
    assert.equal(location.searchParams.get("plan_id"), "10");
    assert.equal(location.searchParams.get("period_id"), "102");
  }
});

test("does not redirect off-origin when return_path is unsafe or too long", async () => {
  const unsafePaths = [
    "https://evil.example/phish",
    "//evil.example",
    "/..//evil.example",
    "/.//evil.example",
    "/a/..//evil.example",
    `/support?q=${"a".repeat(520)}`,
  ];
  for (const [index, unsafe] of unsafePaths.entries()) {
    const state = `state-unsafe-next-${index}`;
    resetHarness([state]);
    const browser = freshBrowser();
    const started = await startExternal(
      "google",
      browser,
      `?return_path=${encodeURIComponent(unsafe)}`,
    );
    assert.equal(started.response.status, 200);
    const opts = harness.externalInitCalls[0]?.opts as { returnPath?: string } | undefined;
    assert.equal(opts?.returnPath, undefined, `must omit ${unsafe}`);
    const callback = await externalCallback("google", browser, queryFor("mock-code", state));
    assert.equal(new URL(callback.headers.get("location")!).pathname, "/dashboard");
  }
});
