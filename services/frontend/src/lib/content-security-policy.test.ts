import assert from "node:assert/strict";
import test from "node:test";
import { spawnSync } from "node:child_process";

const VALID_ENV = {
  JWT_SECRET: "j".repeat(40),
  NEXT_PUBLIC_SITE_URL: "https://cabinet.example.com",
};

test("page CSP allows the Telegram avatar CDN redirect target", () => {
  const result = spawnSync(
    process.execPath,
    [
      "--input-type=module",
      "-e",
      `const { default: config } = await import("./next.config.mjs");
       const headers = await config.headers();
       for (const entry of headers) {
         for (const header of entry.headers) {
           if (header.key === "Content-Security-Policy") process.stdout.write(header.value + "\\n");
         }
       }`,
    ],
    {
      cwd: new URL("../../", import.meta.url),
      encoding: "utf8",
      env: { NODE_ENV: "test", ...VALID_ENV },
    },
  );

  assert.equal(result.status, 0, result.stderr);
  const policies = result.stdout.trim().split("\n").filter(Boolean);
  assert.equal(policies.length, 2);

  for (const policy of policies) {
    const imgSrc = policy
      .split(";")
      .map((directive) => directive.trim())
      .find((directive) => directive.startsWith("img-src "));
    assert.ok(imgSrc, `missing img-src directive: ${policy}`);
    assert.match(imgSrc, /(?:^|\s)https:\/\/t\.me(?:\s|$)/);
    assert.match(imgSrc, /(?:^|\s)https:\/\/\*\.telesco\.pe(?:\s|$)/);
    assert.doesNotMatch(policy, /cdn\.twentur\.com/);
  }
});
