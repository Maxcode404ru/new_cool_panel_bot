import assert from "node:assert/strict";
import test from "node:test";
import { EXTERNAL_AUTH_PROVIDERS } from "./provider-constants.ts";
import { EXTERNAL_AUTH_PUBLIC_PATHS } from "./public-auth-paths.ts";

test("every external provider exposes only canonical /api/auth public paths", () => {
  const providers = EXTERNAL_AUTH_PROVIDERS.filter((provider) => provider !== "telegram");
  for (const provider of providers) {
    for (const path of [
      `/api/auth/${provider}/login`,
      `/api/auth/${provider}/callback`,
    ]) {
      assert.ok(EXTERNAL_AUTH_PUBLIC_PATHS.includes(path), path);
    }
  }
  assert.equal(EXTERNAL_AUTH_PUBLIC_PATHS.some((path) => path.includes("telegram")), false);
  assert.equal(EXTERNAL_AUTH_PUBLIC_PATHS.some((path) => path.startsWith("/auth/")), false);
  assert.equal(new Set(EXTERNAL_AUTH_PUBLIC_PATHS).size, EXTERNAL_AUTH_PUBLIC_PATHS.length);
});
