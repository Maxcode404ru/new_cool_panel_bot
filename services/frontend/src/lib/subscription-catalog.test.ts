import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";

const ru = JSON.parse(readFileSync(new URL("../locales/ru.json", import.meta.url), "utf8")) as {
  subscription: Record<string, string>;
};
const en = JSON.parse(readFileSync(new URL("../locales/en.json", import.meta.url), "utf8")) as {
  subscription: Record<string, string>;
};

const script = String.raw`
  import { registerHooks } from "node:module";
  import { existsSync, readFileSync, statSync } from "node:fs";
  import { fileURLToPath, pathToFileURL } from "node:url";
  import path from "node:path";
  import ts from "typescript";

  const cwd = process.cwd();
  const root = path.join(cwd, "src");
  const harness = {
    lang: "ru",
    mode: "current",
    redirects: [],
    calls: [],
    personalPlanRequests: 0,
    publicPlanRequests: 0,
    fetchBackend: async (input, init) => {
      const url = new URL(input);
      const auth = new Headers(init.headers).get("authorization");
      harness.calls.push({ path: url.pathname, auth, method: init.method || "GET" });
      if (url.pathname === "/api/me/subscription") {
        return Response.json({
          subscription_status: "active",
          current_plan_id: 10,
          current_plan_period_id: 102,
          current_plan_name: "STANDARD",
          current_plan_display_name: "СТАНДАРТ",
          subscription_expires_at: "2027-01-01T00:00:00Z",
          traffic_limit_bytes: 1000000,
          traffic_used_bytes: 100,
          device_limit: 3,
          device_limit_max: 5,
          device_addon_count: 0,
          device_addon_pending_count: null,
          devices_connected: 0,
          subscription_url: "https://sub.example/x",
          squads: [],
          renewal_price: "100.00",
          renewal_duration_days: 30,
          renewal_plan_price: "100.00",
          renewal_device_addon_price: "0.00",
        });
      }
      if (url.pathname === "/api/me/devices") return Response.json([]);
      if (url.pathname === "/api/exchange-rate") {
        return Response.json({ usd_rub_rate: "90.00", updated_at: "2026-12-15T00:00:00Z" });
      }
      if (url.pathname === "/api/me/balance/payment-methods") return Response.json([]);
      if (url.pathname === "/api/me/promo/telegram-community") {
        return Response.json({
          enabled: false,
          community_name: null,
          join_url: null,
          discount_percent: null,
          plan_ids: [],
          is_member: null,
          verified_at: null,
        });
      }
      if (url.pathname === "/api/me") {
        return Response.json({
          telegram_id: 1,
          username: "user",
          first_name: "User",
          last_name: null,
          registered_at: "2026-01-01T00:00:00Z",
          subscription_status: "active",
          subscription_expires_at: "2027-01-01T00:00:00Z",
          traffic_limit_bytes: 1000000,
          traffic_used_bytes: 100,
          device_limit: 3,
          device_addon_count: 0,
          devices_connected: 0,
          balance: "100.00",
          current_plan_name: "STANDARD",
          privilege_id: 1,
          privilege_name: "Base",
          notifications_muted: false,
          email: null,
          autopay_enabled: true,
        });
      }
      if (url.pathname === "/api/plans") {
        const currentPlan = {
          id: 10,
          name: "STANDARD",
          display_name: "СТАНДАРТ",
          short_name: "STD",
          price: "100.00",
          duration_days: 30,
          traffic_limit_bytes: 1000000,
          device_limit: 3,
          device_limit_max: 5,
          plan_type: "periodic",
          periods: [
            { id: 101, duration_days: 30, price: "100.00" },
            { id: 102, duration_days: 90, price: "250.00" },
          ],
        };
        const otherPlan = {
          id: 20,
          name: "OTHER",
          display_name: "ДРУГОЙ",
          short_name: "OTH",
          price: "200.00",
          duration_days: 30,
          traffic_limit_bytes: null,
          device_limit: 5,
          device_limit_max: 8,
          plan_type: "periodic",
          periods: [{ id: 201, duration_days: 30, price: "200.00" }],
        };
        if (auth) {
          harness.personalPlanRequests += 1;
          if (harness.mode === "network-fail") {
            throw new TypeError("fetch failed", {
              cause: Object.assign(new Error("connect ECONNREFUSED 10.0.0.2:8080"), { code: "ECONNREFUSED" }),
            });
          }
          if (harness.mode === "http-fail") {
            return Response.json({ detail: "internal_error" }, { status: 500 });
          }
          if (harness.mode === "auth") {
            return Response.json({ detail: "invalid_token" }, { status: 401 });
          }
          if (harness.mode === "maintenance") {
            return Response.json({ detail: "maintenance_active" }, { status: 503 });
          }
          if (harness.mode === "turnstile") {
            return Response.json(
              { detail: "turnstile_required", captcha_required: true, captcha_challenge: "signed-challenge" },
              { status: 403 },
            );
          }
          if (harness.mode === "missing-plan") return Response.json([otherPlan]);
          return Response.json([currentPlan]);
        }
        harness.publicPlanRequests += 1;
        // Always include the current plan in the anonymous catalog to prove it
        // is never substituted for a failed personal catalog.
        return Response.json([currentPlan, otherPlan]);
      }
      return Response.json({ detail: "not_found" }, { status: 404 });
    },
  };
  globalThis.__subscriptionCatalogHarness = harness;

  const nextHeaders = [
    "export async function cookies() {",
    "  return { get(name) { return name === 'ttx_session' ? { value: 'test-session' } : undefined; } };",
    "}",
    "export async function headers() {",
    "  const h = globalThis.__subscriptionCatalogHarness;",
    "  return new Headers({ 'x-twentur-locale': h.lang, 'x-twentur-pathname': '/subscription' });",
    "}",
  ].join("\n");
  const nextNavigation = [
    "export function redirect(url) {",
    "  globalThis.__subscriptionCatalogHarness.redirects.push(url);",
    "  const error = new Error('NEXT_REDIRECT');",
    "  error.__redirect = url;",
    "  throw error;",
    "}",
    "export function notFound() { throw new Error('NOT_FOUND'); }",
    "export function forbidden() { throw new Error('FORBIDDEN'); }",
    "export function useRouter() { return { refresh() {}, push() {}, replace() {}, prefetch() {} }; }",
    "export function usePathname() { return '/subscription'; }",
    "export function useSearchParams() { return new URLSearchParams(); }",
    "export function useParams() { return {}; }",
  ].join("\n");
  const nextLink = [
    "import { createElement } from 'react';",
    "export default function Link({ href, children, ...props }) {",
    "  return createElement('a', { href: typeof href === 'string' ? href : String(href), ...props }, children);",
    "}",
  ].join("\n");
  const dispatcherMock = [
    "export async function fetchBackend(input, init) {",
    "  return globalThis.__subscriptionCatalogHarness.fetchBackend(input, init);",
    "}",
  ].join("\n");

  function resolveFile(base) {
    for (const candidate of [base, base + ".ts", base + ".tsx", base + ".json", base + "/index.ts", base + "/index.tsx"]) {
      if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
    }
    return null;
  }

  registerHooks({
    resolve(specifier, context, nextResolve) {
      if (specifier === "next/headers") return { url: "data:text/javascript," + encodeURIComponent(nextHeaders), shortCircuit: true };
      if (specifier === "next/navigation") return { url: "data:text/javascript," + encodeURIComponent(nextNavigation), shortCircuit: true };
      if (specifier === "next/link") return { url: "data:text/javascript," + encodeURIComponent(nextLink), shortCircuit: true };
      if (specifier === "server-only") return { url: "data:text/javascript,", shortCircuit: true };
      if (specifier.endsWith("backend-dispatcher.ts") || specifier.endsWith("backend-dispatcher")) {
        return { url: "data:text/javascript," + encodeURIComponent(dispatcherMock), shortCircuit: true };
      }
      if (specifier.startsWith("@/")) {
        const file = resolveFile(path.join(root, specifier.slice(2)));
        if (file) return { url: pathToFileURL(file).href, shortCircuit: true };
      }
      if (context.parentURL && context.parentURL.startsWith("data:") && !specifier.startsWith(".") && !specifier.startsWith("/") && !specifier.startsWith("file:") && !specifier.startsWith("data:")) {
        return nextResolve(specifier, { ...context, parentURL: pathToFileURL(path.join(cwd, "package.json")).href });
      }
      if ((specifier.startsWith("./") || specifier.startsWith("../")) && context.parentURL && context.parentURL.startsWith("file:")) {
        const file = resolveFile(fileURLToPath(new URL(specifier, context.parentURL)));
        if (file) return { url: pathToFileURL(file).href, shortCircuit: true };
      }
      return nextResolve(specifier, context);
    },
    load(url, context, nextLoad) {
      if (url.startsWith("file:") && (url.endsWith(".ts") || url.endsWith(".tsx"))) {
        const source = readFileSync(new URL(url), "utf8");
        const output = ts.transpileModule(source, {
          fileName: fileURLToPath(url),
          compilerOptions: {
            module: ts.ModuleKind.ESNext,
            target: ts.ScriptTarget.ES2022,
            jsx: ts.JsxEmit.ReactJSX,
            isolatedModules: true,
          },
        });
        return { format: "module", source: output.outputText, shortCircuit: true };
      }
      if (url.startsWith("file:") && url.endsWith(".json")) {
        return { format: "module", source: "export default " + readFileSync(new URL(url), "utf8") + ";", shortCircuit: true };
      }
      return nextLoad(url, context);
    },
  });

  process.env.BACKEND_INTERNAL_URL = "https://backend.invalid";
  const info = console.info;
  console.info = () => {};
  const ReactDOMServer = (await import("react-dom/server")).default;
  const pageModule = await import(pathToFileURL(path.join(root, "app/(cabinet)/subscription/page.tsx")).href);

  async function renderPage() {
    const element = await pageModule.default();
    return ReactDOMServer.renderToStaticMarkup(element);
  }
  async function renderRedirect(mode) {
    harness.mode = mode;
    harness.redirects = [];
    try {
      const html = await renderPage();
      return { rendered: true, html, redirect: null };
    } catch (error) {
      return { rendered: false, html: null, redirect: error && error.__redirect ? error.__redirect : String(error) };
    }
  }

  const results = {};
  harness.lang = "ru";
  harness.mode = "network-fail";
  harness.personalPlanRequests = 0;
  harness.publicPlanRequests = 0;
  results.failure = {
    html: await renderPage(),
    personalPlanRequests: harness.personalPlanRequests,
    publicPlanRequests: harness.publicPlanRequests,
  };

  harness.mode = "current";
  results.recovery = { html: await renderPage() };

  harness.mode = "http-fail";
  harness.personalPlanRequests = 0;
  results.failure500 = {
    html: await renderPage(),
    personalPlanRequests: harness.personalPlanRequests,
  };

  harness.lang = "en";
  harness.mode = "network-fail";
  results.failureEn = { html: await renderPage() };

  harness.lang = "ru";
  harness.mode = "missing-plan";
  results.missingPlan = { html: await renderPage() };

  harness.mode = "current";
  results.currentPeriod = { html: await renderPage() };

  results.authRedirect = await renderRedirect("auth");
  results.maintenanceRedirect = await renderRedirect("maintenance");
  results.turnstileRedirect = await renderRedirect("turnstile");

  console.info = info;
  console.log(JSON.stringify(results));
`;

const results = JSON.parse(execFileSync(process.execPath, ["--input-type=module", "-e", script], {
  encoding: "utf8",
  cwd: process.cwd(),
})) as Record<string, {
  html?: string | null;
  redirect?: string | null;
  rendered?: boolean;
  personalPlanRequests?: number;
  publicPlanRequests?: number;
}>;

function htmlOf(name: string): string {
  const value = results[name]?.html;
  if (typeof value !== "string") assert.fail(`${name} html`);
  return value;
}

test("active plan keeps its card and retry on catalog failure after GET retries without suggesting another plan", () => {
  const html = htmlOf("failure");
  assert.equal(results.failure.personalPlanRequests, 2);
  assert.equal(results.failure.publicPlanRequests, 1);
  assert.match(html, /Активна/);
  assert.match(html, /СТАНДАРТ/);
  assert.match(html, /Не удалось загрузить каталог тарифов\. Попробуйте обновить страницу\./);
  assert.match(html, /<form[^>]*>[\s\S]*?type="submit"[\s\S]*?Обновить<\/button>/);
  assert.doesNotMatch(html, /Продление текущего тарифа сейчас недоступно/);
  assert.doesNotMatch(html, /Сменить тариф/);
  assert.doesNotMatch(html, /href="\/subscription\/manage"/);
  assert.doesNotMatch(html, /type="button"[^>]*>Продлить тариф<\/button>/);
});

test("catalog failure shows a neutral English message with retry", () => {
  const html = htmlOf("failureEn");
  assert.match(html, /Could not load the plan catalog\. Please refresh the page and try again\./);
  assert.match(html, /type="submit"[^>]*>Refresh<\/button>/);
  assert.doesNotMatch(html, /Renewal of the current plan is currently unavailable/);
  assert.doesNotMatch(html, /Change plan/);
  assert.equal(en.subscription.renewal_catalog_unavailable_notice, "Could not load the plan catalog. Please refresh the page and try again.");
});

test("HTTP catalog failure is handled as a retryable catalog error instead of an unavailable renewal", () => {
  const html = htmlOf("failure500");
  assert.equal(results.failure500.personalPlanRequests, 1);
  assert.match(html, /Не удалось загрузить каталог тарифов/);
  assert.match(html, /type="submit"[^>]*>Обновить<\/button>/);
  assert.doesNotMatch(html, /Продление текущего тарифа сейчас недоступно/);
  assert.doesNotMatch(html, /Сменить тариф/);
});

test("successful personal catalog without the current plan keeps the existing unavailable renewal notice", () => {
  const html = htmlOf("missingPlan");
  assert.match(html, new RegExp(ru.subscription.renewal_plan_unavailable_notice.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  assert.doesNotMatch(html, /Не удалось загрузить каталог тарифов/);
  assert.match(html, /Сменить тариф/);
  assert.doesNotMatch(html, /type="submit"[^>]*>Обновить<\/button>/);
});

test("successful personal catalog with the current period keeps normal renewal available", () => {
  const html = htmlOf("currentPeriod");
  assert.doesNotMatch(html, /Продление текущего тарифа сейчас недоступно/);
  assert.doesNotMatch(html, /Не удалось загрузить каталог тарифов/);
  assert.match(html, /type="button"[^>]*>Продлить тариф<\/button>/);
  assert.match(html, /Сменить тариф/);
});

test("recovery after a catalog error restores normal renewal on the next load", () => {
  const html = htmlOf("recovery");
  assert.doesNotMatch(html, /Не удалось загрузить каталог тарифов/);
  assert.doesNotMatch(html, /Продление текущего тарифа сейчас недоступно/);
  assert.match(html, /type="button"[^>]*>Продлить тариф<\/button>/);
  assert.match(html, /href="\/subscription\/manage"[^>]*>Сменить тариф<\/a>/);
});

test("auth, maintenance and Turnstile redirects propagate instead of becoming a catalog error", () => {
  assert.equal(results.authRedirect.rendered, false);
  assert.equal(results.authRedirect.redirect, "/api/auth/clear-session?error=expired");
  assert.equal(results.maintenanceRedirect.rendered, false);
  assert.equal(results.maintenanceRedirect.redirect, "/dashboard");
  assert.equal(results.turnstileRedirect.rendered, false);
  assert.equal(results.turnstileRedirect.redirect, "/turnstile?return=%2Fsubscription");
});
