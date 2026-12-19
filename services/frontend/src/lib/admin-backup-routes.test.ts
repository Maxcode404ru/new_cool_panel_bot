import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks, stripTypeScriptTypes } from "node:module";
import test from "node:test";

const harness = {
  calls: [] as { path: string; method: string; body: unknown; token: string | undefined }[],
  responses: [] as Response[],
  denySession: false,
};
Reflect.set(globalThis, "__adminBackupRouteHarness", harness);

const clientUrl = new URL("./api/client.ts", import.meta.url).href;

const mocks: Record<string, string> = {
  "@/lib/api/client": `
    export class BackendError extends Error {
      constructor(status, message, detail) {
        super(message);
        this.status = status;
        this.detail = detail;
      }
    }
    export class BackendUnreachableError extends Error {}
    export async function backendFetch(path, init = {}) {
      const h = globalThis.__adminBackupRouteHarness;
      h.calls.push({
        path,
        method: init.method ?? "GET",
        body: typeof init.body === "string" ? JSON.parse(init.body) : null,
        token: init.token,
      });
      const response = h.responses.shift();
      if (!response) throw new Error("Unexpected backend request");
      return response;
    }`,
  "@/lib/route-guard": `
    import { NextResponse } from "next/server.js";
    export async function requireAdminSession() {
      return globalThis.__adminBackupRouteHarness.denySession
        ? NextResponse.json({ error: "unauthorized" }, { status: 401 })
        : { token: "test-token", session: { permissions: ["*"] } };
    }`,
  "@/lib/turnstile-error-response": `export function turnstileErrorResponse() { return null; }`,
};

registerHooks({
  load(url, context, nextLoad) {
    if (url === clientUrl) {
      return {
        format: "module",
        source: stripTypeScriptTypes(readFileSync(new URL(url), "utf8"), { mode: "transform" }),
        shortCircuit: true,
      };
    }
    return nextLoad(url, context);
  },
  resolve(specifier, context, nextResolve) {
    if (mocks[specifier]) {
      return { url: `data:text/javascript,${encodeURIComponent(mocks[specifier])}`, shortCircuit: true };
    }
    if (specifier === "./backend-request" && context.parentURL === clientUrl) {
      return {
        url: `data:text/javascript,${encodeURIComponent("export async function requestBackend() { throw new Error('unused'); }")}`,
        shortCircuit: true,
      };
    }
    if (specifier === "next/server" || specifier === "next/server.js") {
      return nextResolve("next/server.js", { ...context, parentURL: import.meta.url });
    }
    if (specifier.startsWith("@/lib/")) {
      return { url: new URL(`./${specifier.slice(6)}.ts`, import.meta.url).href, shortCircuit: true };
    }
    if (specifier.startsWith(".") && context.parentURL?.startsWith("file:")) {
      const url = new URL(`${specifier}.ts`, context.parentURL);
      if (existsSync(url)) return { url: url.href, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
});

const settingsRoute = await import("../app/api/cabinet/admin/backups/settings/route.ts");
const storagesRoute = await import("../app/api/cabinet/admin/backups/storages/route.ts");
const storageRoute = await import("../app/api/cabinet/admin/backups/storages/[id]/route.ts");
const storageTestRoute = await import("../app/api/cabinet/admin/backups/storages/[id]/test/route.ts");
const jobsRoute = await import("../app/api/cabinet/admin/backups/jobs/route.ts");
const jobRoute = await import("../app/api/cabinet/admin/backups/jobs/[id]/route.ts");
const filesRoute = await import("../app/api/cabinet/admin/backups/files/route.ts");
const fileRoute = await import("../app/api/cabinet/admin/backups/files/[filename]/route.ts");

function reset(response?: Response, denySession = false) {
  harness.calls = [];
  harness.responses = response ? [response] : [];
  harness.denySession = denySession;
}

function request(path: string, method = "GET", body?: unknown): Request {
  return new Request(`https://frontend.test${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

function lastCall() {
  assert.equal(harness.calls.length, 1);
  return harness.calls[0];
}

test("backup proxies reject a missing admin session before calling the backend", async () => {
  reset(undefined, true);
  const response = await settingsRoute.GET(request("/api/cabinet/admin/backups/settings"));
  assert.equal(response.status, 401);
  assert.equal(harness.calls.length, 0);
});

test("settings PATCH forwards only the allowed policy and write-only fields", async () => {
  reset(Response.json({ database_time: "05:00", password_configured: true }));
  const response = await settingsRoute.PATCH(request(
    "/api/cabinet/admin/backups/settings",
    "PATCH",
    { database_time: "05:00", password: "generated", sql: "DROP TABLE users" },
  ));
  assert.equal(response.status, 200);
  const call = lastCall();
  assert.equal(call.path, "/admin/backups/settings");
  assert.equal(call.method, "PATCH");
  assert.equal(call.token, "test-token");
  assert.deepEqual(call.body, { database_time: "05:00", password: "generated" });
});

test("backend field validation becomes a safe frontend error", async () => {
  reset(Response.json({ detail: [{ loc: ["body", "database_time"] }] }, { status: 422 }));
  const response = await settingsRoute.PATCH(request(
    "/api/cabinet/admin/backups/settings",
    "PATCH",
    { database_time: "bad" },
  ));
  assert.equal(response.status, 422);
  assert.deepEqual(await response.json(), { error: "invalid_backup_time" });

  reset(Response.json({ detail: "internal stack trace" }, { status: 500 }));
  const unknown = await settingsRoute.PATCH(request(
    "/api/cabinet/admin/backups/settings",
    "PATCH",
    { database_time: "04:00" },
  ));
  assert.deepEqual(await unknown.json(), { error: "request_failed" });
});

test("storage routes validate ids and filter create/update fields", async () => {
  reset(Response.json({ id: 3, name: "primary" }, { status: 201 }));
  const created = await storagesRoute.POST(request(
    "/api/cabinet/admin/backups/storages",
    "POST",
    { name: "primary", bucket: "backup", region: "ru-1", access_key: "a", secret_key: "s", endpoint: null, prefix: "ttxvpn-backup", enabled: true, retention_days: 0, extra: "ignored" },
  ));
  assert.equal(created.status, 201);
  assert.deepEqual(lastCall().body, {
    name: "primary",
    bucket: "backup",
    region: "ru-1",
    access_key: "a",
    secret_key: "s",
    endpoint: null,
    prefix: "ttxvpn-backup",
    enabled: true,
    retention_days: 0,
  });

  reset(undefined);
  const invalid = await storageRoute.DELETE(request("/api/cabinet/admin/backups/storages/0", "DELETE"), {
    params: Promise.resolve({ id: "0" }),
  });
  assert.equal(invalid.status, 404);
  assert.equal(harness.calls.length, 0);

  reset(Response.json({ readable: true }));
  const tested = await storageTestRoute.POST(request("/api/cabinet/admin/backups/storages/3/test", "POST"), {
    params: Promise.resolve({ id: "3" }),
  });
  assert.equal(tested.status, 200);
  assert.equal(lastCall().path, "/admin/backups/storages/3/test");
});

test("job routes preserve the manual 202 and reject malformed job ids", async () => {
  reset(Response.json({ id: "a".repeat(32), status: "queued" }, { status: 202 }));
  const created = await jobsRoute.POST(request("/api/cabinet/admin/backups/jobs", "POST"));
  assert.equal(created.status, 202);
  assert.equal(lastCall().method, "POST");

  reset(undefined);
  const invalid = await jobRoute.GET(request("/api/cabinet/admin/backups/jobs/bad id"), {
    params: Promise.resolve({ id: "bad id" }),
  });
  assert.equal(invalid.status, 404);
  assert.equal(harness.calls.length, 0);
});

test("file listing forwards only storage_id and cursor", async () => {
  reset(Response.json({ items: [], next_cursor: null }));
  const response = await filesRoute.GET(request(
    "/api/cabinet/admin/backups/files?storage_id=7&cursor=abc&unexpected=1",
  ));
  assert.equal(response.status, 200);
  assert.equal(lastCall().path, "/admin/backups/files?storage_id=7&cursor=abc");
});

test("downloads stream backend bytes with safe attachment headers", async () => {
  reset(new Response("archive-bytes", {
    status: 200,
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Disposition": 'attachment; filename="recovery_1.7z"',
    },
  }));
  const response = await fileRoute.GET(
    request("/api/cabinet/admin/backups/files/recovery_1.7z?storage_id=7"),
    { params: Promise.resolve({ filename: "recovery_1.7z" }) },
  );
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("content-disposition"), 'attachment; filename="recovery_1.7z"');
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("x-content-type-options"), "nosniff");
  assert.equal(await response.text(), "archive-bytes");
  assert.equal(lastCall().path, "/admin/backups/files/recovery_1.7z?storage_id=7");

  reset(undefined);
  const rejected = await fileRoute.GET(
    request("/api/cabinet/admin/backups/files/bad%20name"),
    { params: Promise.resolve({ filename: "bad name" }) },
  );
  assert.equal(rejected.status, 404);
  assert.equal(harness.calls.length, 0);
});

test("file deletion returns 204 and never streams a body", async () => {
  reset(new Response(null, { status: 204 }));
  const response = await fileRoute.DELETE(
    request("/api/cabinet/admin/backups/files/recovery_1.7z?storage_id=7", "DELETE"),
    { params: Promise.resolve({ filename: "recovery_1.7z" }) },
  );
  assert.equal(response.status, 204);
  assert.equal(await response.text(), "");
  assert.equal(lastCall().method, "DELETE");
  assert.equal(lastCall().path, "/admin/backups/files/recovery_1.7z?storage_id=7");
});
