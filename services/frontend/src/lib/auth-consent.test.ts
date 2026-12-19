import assert from "node:assert/strict";
import test from "node:test";
import { registerHooks } from "node:module";

type Cookie = { name: string; value: string };
type CookieStore = {
  get(name: string): Cookie | undefined;
  getAll(): Cookie[];
};

const harness = {
  cookies: [] as Cookie[],
  loginCodeCalls: [] as { campaignLabel?: string; termsAccepted?: boolean }[],
  webAppCalls: [] as {
    initData: string;
    opts: { campaignLabel?: string; termsAccepted?: boolean };
  }[],
  statusCalls: [] as string[],
  token: "",
};
(globalThis as typeof globalThis & { __authConsentHarness?: typeof harness }).__authConsentHarness = harness;

const mockModules: Record<string, string> = {
  "next/headers": `
    export async function cookies() {
      const jar = globalThis.__authConsentHarness.cookies;
      return {
        get(name) {
          return jar.find((cookie) => cookie.name === name);
        },
        getAll() {
          return jar;
        },
      };
    }
  `,
  "@/lib/api": `
    export class BackendError extends Error {
      constructor(status, message, detail, retryAfterSeconds) {
        super(message);
        this.status = status;
        this.detail = detail;
        this.retryAfterSeconds = retryAfterSeconds;
      }
    }
    export async function createTelegramLoginCode(opts = {}) {
      const h = globalThis.__authConsentHarness;
      h.loginCodeCalls.push(opts);
      return { code: "LOGIN1", poll_token: "poll-token", expires_at: new Date(Date.now() + 60_000).toISOString() };
    }
    export async function telegramWebAppAuth(initData, opts = {}) {
      const h = globalThis.__authConsentHarness;
      h.webAppCalls.push({ initData, opts });
      return {
        access_token: h.token,
        token_type: "bearer",
        user_id: 1,
        telegram_id: 42,
        is_admin: false,
        username: null,
        first_name: null,
      };
    }
    export async function telegramLoginCodeStatus(pollToken) {
      const h = globalThis.__authConsentHarness;
      h.statusCalls.push(pollToken);
      return {
        status: "confirmed",
        session: {
          access_token: h.token,
          token_type: "bearer",
          user_id: 1,
          telegram_id: 42,
          is_admin: false,
          username: null,
          first_name: null,
        },
      };
    }
    export async function bindReferral() {
      return { success: true, reason: "ok" };
    }
  `,
  "@/lib/turnstile-error-response": `export function turnstileErrorResponse() { return null; }`,
  "@/lib/request": `export function isSecureRequest() { return true; }`,
};

registerHooks({
  resolve(specifier, context, nextResolve) {
    const source = mockModules[specifier];
    if (source) {
      return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
    }
    if (specifier === "next/server") return nextResolve("next/server.js", context);
    if (specifier.startsWith("@/lib/")) {
      return { url: new URL(`./${specifier.slice("@/lib/".length)}.ts`, import.meta.url).href, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

const { SignJWT } = await import("jose");
harness.token = await new SignJWT({ permissions: [] })
  .setProtectedHeader({ alg: "HS256" })
  .setSubject("42")
  .setIssuedAt()
  .setExpirationTime("1h")
  .sign(new TextEncoder().encode("auth-consent-test-secret"));

const { hasTermsConsent } = await import("./auth-consent.ts");
const loginCodeRoute = await import("../app/api/auth/login-code/route.ts");
const loginCodeStatusRoute = await import("../app/api/auth/login-code/status/route.ts");
const webAppRoute = await import("../app/api/auth/telegram/webapp/route.ts");

function reset(cookies: Cookie[] = []) {
  harness.cookies = cookies.map((cookie) => ({ ...cookie }));
  harness.loginCodeCalls.length = 0;
  harness.webAppCalls.length = 0;
  harness.statusCalls.length = 0;
}

function getSetCookieLines(response: Response): string[] {
  const headers = response.headers as Headers & { getSetCookie?: () => string[] };
  if (headers.getSetCookie) return headers.getSetCookie();
  const line = headers.get("set-cookie");
  return line ? line.split(/, (?=[^;,]+=)/) : [];
}

function setsCookie(response: Response, name: string): boolean {
  return getSetCookieLines(response).some((line) => line.split(";")[0].startsWith(`${name}=`));
}

test("hasTermsConsent accepts only an explicit true value", () => {
  assert.equal(hasTermsConsent(true), true);
  assert.equal(hasTermsConsent("true"), true);
  for (const value of [undefined, null, false, "false", "1", 1, {}, []]) {
    assert.equal(hasTermsConsent(value), false, `rejects ${JSON.stringify(value)}`);
  }
});

test("login-code init requires consent before reaching the backend", async () => {
  reset([{ name: "ttx_campaign", value: "spring" }]);
  const denied = await loginCodeRoute.POST(new Request("https://frontend.example/api/auth/login-code", { method: "POST" }));
  assert.equal(denied.status, 400);
  assert.deepEqual(await denied.json(), { error: "terms_required" });
  assert.equal(harness.loginCodeCalls.length, 0);

  const allowed = await loginCodeRoute.POST(
    new Request("https://frontend.example/api/auth/login-code?terms_accepted=true", { method: "POST" }),
  );
  assert.equal(allowed.status, 200);
  assert.deepEqual(harness.loginCodeCalls, [{ campaignLabel: "spring", termsAccepted: true }]);
});

test("Mini App auth requires consent in the body before reaching the backend", async () => {
  reset();
  const denied = await webAppRoute.POST(new Request("https://frontend.example/api/auth/telegram/webapp", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ init_data: "signed-init-data" }),
  }));
  assert.equal(denied.status, 400);
  assert.deepEqual(await denied.json(), { error: "terms_required" });
  assert.equal(harness.webAppCalls.length, 0);
  assert.equal(setsCookie(denied, "ttx_session"), false);

  const explicitFalse = await webAppRoute.POST(new Request("https://frontend.example/api/auth/telegram/webapp", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ init_data: "signed-init-data", terms_accepted: false }),
  }));
  assert.equal(explicitFalse.status, 400);
  assert.equal(harness.webAppCalls.length, 0);
});

test("Mini App auth forwards consent and sets the session after a successful exchange", async () => {
  reset([{ name: "ttx_campaign", value: "spring" }]);
  const response = await webAppRoute.POST(new Request("https://frontend.example/api/auth/telegram/webapp", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ init_data: "signed-init-data", terms_accepted: true }),
  }));
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { ok: true });
  assert.deepEqual(harness.webAppCalls, [{
    initData: "signed-init-data",
    opts: { campaignLabel: "spring", termsAccepted: true },
  }]);
  assert.equal(setsCookie(response, "ttx_session"), true);
});

test("login-code confirmation issues a session after the code was confirmed", async () => {
  reset([{ name: "ttx_campaign", value: "spring" }]);
  const response = await loginCodeStatusRoute.POST(new Request("https://frontend.example/api/auth/login-code/status", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ poll_token: "poll-token" }),
  }));
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { status: "confirmed" });
  assert.deepEqual(harness.statusCalls, ["poll-token"]);
  assert.equal(setsCookie(response, "ttx_session"), true);
});
