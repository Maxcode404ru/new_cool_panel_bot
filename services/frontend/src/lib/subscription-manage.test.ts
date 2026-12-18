import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";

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
    searchParams: {},
    calls: [],
    fetchBackend: async (input, init) => {
      const url = new URL(input);
      const auth = new Headers(init.headers).get("authorization");
      harness.calls.push({ path: url.pathname, method: init.method || "GET", auth });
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
          renewal_duration_days: 90,
          renewal_plan_price: "100.00",
          renewal_device_addon_price: "0.00",
        });
      }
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
        const standard = {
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
        const other = {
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
        const daily = {
          id: 30,
          name: "DAILY",
          display_name: "СУТОЧНЫЙ",
          short_name: "DAY",
          price: "49.00",
          duration_days: 1,
          traffic_limit_bytes: null,
          device_limit: 1,
          device_limit_max: null,
          plan_type: "daily",
          periods: [],
        };
        const privatePlan = {
          id: 40,
          name: "PRIVATE",
          display_name: "ПРИВАТНЫЙ",
          short_name: "VIP",
          price: "300.00",
          duration_days: 30,
          traffic_limit_bytes: null,
          device_limit: 5,
          device_limit_max: 8,
          plan_type: "periodic",
          is_public: false,
          periods: [{ id: 401, duration_days: 30, price: "300.00" }],
        };
        const publicOnly = {
          id: 50,
          name: "PUBLIC_ONLY",
          display_name: "ПУБЛИЧНЫЙ",
          short_name: "PUB",
          price: "150.00",
          duration_days: 30,
          traffic_limit_bytes: null,
          device_limit: 2,
          device_limit_max: 4,
          plan_type: "periodic",
          periods: [{ id: 501, duration_days: 30, price: "150.00" }],
        };
        if (auth) {
          return Response.json([standard, other, daily, privatePlan]);
        }
        return Response.json([standard, other, daily, publicOnly]);
      }
      return Response.json({ detail: "not_found" }, { status: 404 });
    },
  };
  globalThis.__subscriptionManageHarness = harness;

  const nextHeaders = [
    "export async function cookies() {",
    "  return { get(name) { return name === 'ttx_session' ? { value: 'test-session' } : undefined; } };",
    "}",
    "export async function headers() {",
    "  const h = globalThis.__subscriptionManageHarness;",
    "  return new Headers({ 'x-twentur-locale': h.lang, 'x-twentur-pathname': '/subscription/manage' });",
    "}",
  ].join("\n");
  const nextNavigation = [
    "export function redirect(url) {",
    "  globalThis.__subscriptionManageHarness.redirects = [url];",
    "  const error = new Error('NEXT_REDIRECT');",
    "  error.__redirect = url;",
    "  throw error;",
    "}",
    "export function notFound() { throw new Error('NOT_FOUND'); }",
    "export function forbidden() { throw new Error('FORBIDDEN'); }",
    "export function useRouter() { return { refresh() {}, push() {}, replace() {}, prefetch() {} }; }",
    "export function usePathname() { return '/subscription/manage'; }",
    "export function useSearchParams() { return new URLSearchParams(); }",
    "export function useParams() { return {}; }",
  ].join("\n");
  const nextLink = [
    "import { createElement } from 'react';",
    "export default function Link({ href, children, ...props }) {",
    "  return createElement('a', { href: typeof href === 'string' ? href : String(href), ...props }, children);",
    "}",
  ].join("\n");
  const checkoutCardMock = [
    "import { createElement } from 'react';",
    "export function PlanCheckoutCard(props) {",
    "  return createElement('div', {",
    "    'data-card-plan': String(props.plan.id),",
    "    'data-auto-open': String(Boolean(props.autoOpen)),",
    "    'data-initial-period': props.initialPeriodId == null ? '' : String(props.initialPeriodId),",
    "    'data-carried-addon': String(props.carriedAddonQuantity ?? 0),",
    "  });",
    "}",
  ].join("\n");
  const dispatcherMock = [
    "export async function fetchBackend(input, init) {",
    "  return globalThis.__subscriptionManageHarness.fetchBackend(input, init);",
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
      if (specifier === "@/components/cabinet/subscription/plan-checkout-card") {
        return { url: "data:text/javascript," + encodeURIComponent(checkoutCardMock), shortCircuit: true };
      }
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
  const pageModule = await import(pathToFileURL(path.join(root, "app/(cabinet)/subscription/manage/page.tsx")).href);

  async function render(params) {
    harness.searchParams = params;
    harness.calls = [];
    const element = await pageModule.default({ searchParams: Promise.resolve(params) });
    return { html: ReactDOMServer.renderToStaticMarkup(element), calls: structuredClone(harness.calls) };
  }

  const results = {};
  results.selected = await render({ plan_id: "10", period_id: "102" });
  results.privatePlan = await render({ plan_id: "40", period_id: "401" });
  results.unavailablePlan = await render({ plan_id: "999", period_id: "101" });
  results.publicOnlyPlan = await render({ plan_id: "50", period_id: "501" });
  results.unavailablePeriod = await render({ plan_id: "10", period_id: "999" });
  results.wrongPeriod = await render({ plan_id: "10", period_id: "201" });
  results.malformed = await render({ plan_id: "10.0", period_id: "102" });
  results.missingPeriod = await render({ plan_id: "10" });
  results.dailyNoPeriod = await render({ plan_id: "30" });
  results.renew = await render({ renew: "1" });
  results.renewWithSelection = await render({ renew: "1", plan_id: "20", period_id: "201" });

  console.info = info;
  console.log(JSON.stringify(results));
`;

const results = JSON.parse(execFileSync(process.execPath, ["--input-type=module", "-e", script], {
  encoding: "utf8",
  cwd: process.cwd(),
})) as Record<string, {
  html: string;
  calls: Array<{ path: string; method: string; auth: string | null }>;
}>;

interface CardState {
  plan: number;
  autoOpen: boolean;
  period: string;
  carried: string;
}

function cards(name: string): CardState[] {
  const html = results[name]?.html;
  assert.equal(typeof html, "string", `${name} html`);
  const matches = [...html.matchAll(/<div data-card-plan="(\d+)" data-auto-open="(true|false)" data-initial-period="([^"]*)" data-carried-addon="(\d+)"><\/div>/g)];
  return matches.map((match) => ({
    plan: Number(match[1]),
    autoOpen: match[2] === "true",
    period: match[3],
    carried: match[4],
  }));
}

function openCard(name: string): CardState | undefined {
  return cards(name).find((card) => card.autoOpen);
}

function assertNoPurchaseOrQuote(name: string) {
  for (const call of results[name]?.calls ?? []) {
    assert.equal(call.path.includes("/purchase"), false, `${name} must not purchase`);
    assert.equal(call.path.includes("/quote"), false, `${name} must not quote during render`);
  }
}

test("selected non-shortest period preselection uses current personal catalog identifiers", () => {
  const selected = openCard("selected");
  assert.deepEqual(selected, { plan: 10, autoOpen: true, period: "102", carried: "0" });
  assert.equal(cards("selected").filter((card) => card.autoOpen).length, 1);
  assert.equal(cards("selected").find((card) => card.plan === 20)?.period, "");
  assertNoPurchaseOrQuote("selected");
});

test("preselection also accepts a personal-only plan and period from the authenticated catalog", () => {
  assert.deepEqual(openCard("privatePlan"), { plan: 40, autoOpen: true, period: "401", carried: "0" });
});

test("unavailable plan or period shows the normal catalog without substituting another plan", () => {
  for (const name of ["unavailablePlan", "publicOnlyPlan", "unavailablePeriod", "wrongPeriod", "malformed", "missingPeriod", "dailyNoPeriod"]) {
    assert.equal(cards(name).length, 4, `${name} should still show all personal plans`);
    assert.equal(cards(name).some((card) => card.autoOpen), false, `${name} must not open a checkout`);
    assert.equal(cards(name).some((card) => card.period !== ""), false, `${name} must not substitute a period`);
    assertNoPurchaseOrQuote(name);
  }
});

test("renew=1 keeps the existing current-plan renewal flow and takes precedence over landing preselection", () => {
  assert.deepEqual(openCard("renew"), { plan: 10, autoOpen: true, period: "102", carried: "0" });
  assert.deepEqual(openCard("renewWithSelection"), { plan: 10, autoOpen: true, period: "102", carried: "0" });
});
