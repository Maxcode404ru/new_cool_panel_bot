import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import { CONFIGURATION_VARIABLES, configurationProblems, isPlaceholder } from "./env-config.ts";

const VALID_ENV = {
  JWT_SECRET: "j".repeat(40),
  NEXT_PUBLIC_SITE_URL: "https://cabinet.example.com",
};

// The monorepo root template is the single tracked template. In the Docker
// test image only this file and the docs are mounted read-only; the runtime
// image never contains the monorepo root.
const MONOREPO_ROOT = process.env.TTXVPN_ROOT
  ?? join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const TEMPLATE = readFileSync(join(MONOREPO_ROOT, ".env.example"), "utf8");

function templateEntries(): Record<string, string> {
  const entries: Record<string, string> = {};
  for (const line of TEMPLATE.split("\n")) {
    const match = /^([A-Z][A-Z0-9_]*)=(.*)$/.exec(line);
    if (match) entries[match[1]] = match[2];
  }
  return entries;
}

function frontendEntries(): Record<string, string> {
  const entries = templateEntries();
  return Object.fromEntries(
    Object.entries(entries).filter(([name]) => (CONFIGURATION_VARIABLES as string[]).includes(name)),
  );
}

test("isPlaceholder: detects unfilled template values only", () => {
  assert.equal(isPlaceholder("<REQUIRED>"), true);
  assert.equal(isPlaceholder(" <REQUIRED> "), true);
  assert.equal(isPlaceholder("<REQUIRED_WHEN_ENABLED>"), true);
  assert.equal(isPlaceholder(undefined), false);
  assert.equal(isPlaceholder(""), false);
  assert.equal(isPlaceholder("https://cabinet.example.com"), false);
  assert.equal(isPlaceholder("prefix-<REQUIRED>"), false);
});

test("configurationProblems: complete configuration passes", () => {
  assert.deepEqual(configurationProblems(VALID_ENV), []);
});

test("configurationProblems: rejects missing, placeholder and short JWT_SECRET", () => {
  for (const value of [undefined, "", "<REQUIRED>", "short-secret"]) {
    const problems = configurationProblems({ ...VALID_ENV, JWT_SECRET: value });
    assert.equal(problems.length, 1);
    assert.match(problems[0], /^JWT_SECRET /);
    if (value) assert.ok(!problems[0].includes(value));
  }
});

test("configurationProblems: rejects missing, placeholder and relative NEXT_PUBLIC_SITE_URL", () => {
  for (const value of [
    undefined,
    "<REQUIRED>",
    "cabinet.example.com",
    "ftp://cabinet.example.com",
    "https://username@cabinet.example.com",
    "https://:password@cabinet.example.com",
    "https://username:password@cabinet.example.com",
  ]) {
    const problems = configurationProblems({ ...VALID_ENV, NEXT_PUBLIC_SITE_URL: value });
    assert.equal(problems.length, 1);
    assert.match(problems[0], /^NEXT_PUBLIC_SITE_URL /);
    if (value?.includes("@")) assert.ok(!problems[0].includes(value));
  }
});

test("configurationProblems: preserves public URL path, query and fragment compatibility", () => {
  for (const value of [
    "https://cabinet.example.com/path",
    "https://cabinet.example.com/path?source=campaign",
    "https://cabinet.example.com/path#return",
  ]) {
    assert.deepEqual(configurationProblems({ ...VALID_ENV, NEXT_PUBLIC_SITE_URL: value }), []);
    assert.deepEqual(configurationProblems({ ...VALID_ENV, NEXT_PUBLIC_SITE_URL: value }, "build"), []);
  }
});

test("configurationProblems: rejects placeholders in optional variables", () => {
  const problems = configurationProblems({ ...VALID_ENV, INTERNAL_API_KEY: "<REQUIRED>" });
  assert.deepEqual(problems, ["INTERNAL_API_KEY is a placeholder; set a real value or leave it empty if optional"]);
});

test(".env.example: contains only section headers and variables", () => {
  for (const line of TEMPLATE.split("\n")) {
    assert.match(line, /^$|^### [A-Z0-9 &/-]+ ###$|^[A-Z][A-Z0-9_]*=/, `unexpected line: ${line}`);
  }
});

test(".env.example: lists every frontend configuration variable exactly once", () => {
  const names = TEMPLATE.split("\n")
    .map((line) => /^([A-Z][A-Z0-9_]*)=/.exec(line)?.[1])
    .filter((name): name is string => Boolean(name));
  for (const name of CONFIGURATION_VARIABLES) {
    assert.equal(names.filter((candidate) => candidate === name).length, 1, name);
  }
});

test(".env.example: unfilled frontend template values are rejected for every <REQUIRED> value", () => {
  const entries = frontendEntries();
  // INTERNAL_API_KEY is shared with backend and required by the unified
  // template; the frontend itself only needs it for error reports.
  const required = Object.keys(entries).filter((name) => entries[name] === "<REQUIRED>");
  assert.deepEqual(required.sort(), ["INTERNAL_API_KEY", "JWT_SECRET", "NEXT_PUBLIC_SITE_URL"]);

  const problems = configurationProblems(entries);
  for (const name of required) {
    assert.ok(problems.some((problem) => problem.startsWith(`${name} `)), name);
  }
});

test(".env.example: no environment-specific domains or bot names", () => {
  assert.doesNotMatch(TEMPLATE, /twentur|TTXVPNbot/i);
});


test("configurationProblems: validates flag types without changing empty defaults", () => {
  for (const name of ["DISABLE_CSP", "SUPPORT_MULTI_IMAGE_ENABLED", "NEXT_TELEMETRY_DISABLED"]) {
    const allowed = name === "NEXT_TELEMETRY_DISABLED" ? [undefined, "", "0", "1"] : [undefined, "", "true", "false"];
    for (const value of allowed) assert.deepEqual(configurationProblems({ ...VALID_ENV, [name]: value }), []);
    for (const value of ["TRUE", "yes", " false ", "2", "<REQUIRED>"]) {
      assert.ok(configurationProblems({ ...VALID_ENV, [name]: value }).some(p => p.startsWith(name)));
    }
  }
});

test("configurationProblems: checks both host and standalone ports", () => {
  for (const name of ["FRONTEND_PORT", "PORT"]) {
    for (const value of [undefined, "", "1", "3000", "53090", "65535"]) {
      assert.deepEqual(configurationProblems({ ...VALID_ENV, [name]: value }), []);
    }
    for (const value of ["0", "65536", "-1", "3.5", "1e3", "3000x", " 3000", "<PORT>"]) {
      assert.ok(configurationProblems({ ...VALID_ENV, [name]: value }).some(p => p.startsWith(name)));
    }
  }
});

test("configurationProblems: validates backend base URL and preserves path prefixes", () => {
  for (const value of [undefined, "http://backend:8080", "https://backend.example.com/prefix", "http://backend:8080/", "http://[::1]:8080"]) {
    assert.deepEqual(configurationProblems({ ...VALID_ENV, BACKEND_INTERNAL_URL: value }), []);
  }
  for (const value of ["", "backend:8080", "ftp://backend", "http://backend:65536", "http://backend:0", "http://backend:0x10", "https://u:p@backend", "https://backend?q=1", "https://backend#x", "<URL>"]) {
    assert.ok(configurationProblems({ ...VALID_ENV, BACKEND_INTERNAL_URL: value }).some(p => p.startsWith("BACKEND_INTERNAL_URL")));
  }
});

test("configurationProblems: build checks only values consumed by the build", () => {
  assert.deepEqual(configurationProblems({ NEXT_PUBLIC_SITE_URL: VALID_ENV.NEXT_PUBLIC_SITE_URL }, "build"), []);
  for (const env of [{}, { NEXT_PUBLIC_SITE_URL: "<REQUIRED>" }, { NEXT_PUBLIC_SITE_URL: "relative" }, { ...VALID_ENV, DISABLE_CSP: "yes" }, { ...VALID_ENV, NEXT_TELEMETRY_DISABLED: "false" }]) {
    assert.ok(configurationProblems(env, "build").length > 0);
  }
  assert.deepEqual(configurationProblems({ ...VALID_ENV, JWT_SECRET: "short", BACKEND_INTERNAL_URL: "bad", PORT: "bad" }, "build"), []);
});

test("configurationProblems: diagnostics never contain configuration values", () => {
  const marker = "invalid-private-value";
  const env = Object.fromEntries(CONFIGURATION_VARIABLES.map(name => [name, marker]));
  assert.ok(!configurationProblems(env).join("\n").includes(marker));
  assert.ok(configurationProblems({ ...VALID_ENV, JWT_SECRET: " ".repeat(40) }).some(p => p.startsWith("JWT_SECRET")));
});


test("configuration entrypoints: next config and startup reject invalid consumed values", () => {
  const build = (env: Record<string, string>) => spawnSync(process.execPath, ["--input-type=module", "-e", "await import('./next.config.mjs')"], {
    cwd: new URL("../../", import.meta.url), encoding: "utf8", env: { NODE_ENV: "test", ...env },
  });
  const start = (env: Record<string, string>) => spawnSync(process.execPath, ["scripts/validate-env.mjs"], {
    cwd: new URL("../../", import.meta.url), encoding: "utf8", env: { NODE_ENV: "test", ...env },
  });
  assert.equal(build(VALID_ENV).status, 0);
  assert.equal(start(VALID_ENV).status, 0);
  for (const [name, value] of [["DISABLE_CSP", "yes"], ["NEXT_PUBLIC_SITE_URL", "relative"], ["NEXT_TELEMETRY_DISABLED", "false"]]) {
    const result = build({ ...VALID_ENV, [name]: value });
    assert.equal(result.status, 1);
    assert.ok(result.stderr.includes(name));
  }
  const publicUrlWithCredentials = "https://synthetic-user:synthetic-password@cabinet.example.com";
  const publicUrlBuildResult = build({ ...VALID_ENV, NEXT_PUBLIC_SITE_URL: publicUrlWithCredentials });
  assert.equal(publicUrlBuildResult.status, 1);
  assert.ok(publicUrlBuildResult.stderr.includes("NEXT_PUBLIC_SITE_URL"));
  assert.ok(!publicUrlBuildResult.stderr.includes("synthetic-password"));
  const publicUrlRuntimeResult = start({ ...VALID_ENV, NEXT_PUBLIC_SITE_URL: publicUrlWithCredentials });
  assert.equal(publicUrlRuntimeResult.status, 1);
  assert.ok(publicUrlRuntimeResult.stderr.includes("NEXT_PUBLIC_SITE_URL"));
  assert.ok(!publicUrlRuntimeResult.stderr.includes("synthetic-password"));
  for (const [name, value] of [["PORT", "0"], ["FRONTEND_PORT", "65536"], ["BACKEND_INTERNAL_URL", "not-a-private-url"], ["SUPPORT_MULTI_IMAGE_ENABLED", "yes"], ["JWT_SECRET", "private-short-marker"]]) {
    const result = start({ ...VALID_ENV, [name]: value });
    assert.equal(result.status, 1);
    assert.ok(result.stderr.includes(name));
    assert.ok(!result.stderr.includes(value));
  }
});
