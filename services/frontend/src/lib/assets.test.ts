import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const MANIFEST = JSON.parse(
  readFileSync(new URL("../../scripts/assets.manifest.json", import.meta.url), "utf8"),
) as { assetVersion: string; assets: Record<string, string> };
const PUBLIC_ROOT = fileURLToPath(new URL("../../public/", import.meta.url));

test("manifest assets are local, present under public, and use safe formats", () => {
  assert.match(MANIFEST.assetVersion, /^[a-z0-9][a-z0-9.-]*$/i);
  for (const [key, path] of Object.entries(MANIFEST.assets)) {
    assert.match(path, /^assets\/(?:icons|fonts)\//, key);
    assert.doesNotMatch(path, /(?:^|\/)\.\.(?:\/|$)|^\/|https?:/i, key);

    const file = join(PUBLIC_ROOT, path);
    assert.ok(existsSync(file), `${key}: missing public/${path}`);
    if (path.endsWith(".svg")) {
      const source = readFileSync(file, "utf8");
      assert.match(source, /^(?:<\?xml[^>]*>\s*)?<svg\b/, key);
      assert.match(source, /\bviewBox="[^"]+"/, `${key}: missing viewBox`);
      assert.doesNotMatch(source, /<script\b|<foreignObject\b|<image\b/i, `${key}: unsafe SVG element`);
      assert.doesNotMatch(source, /javascript:|\son[a-z]+\s*=|(?:xlink:)?href\s*=\s*["']https?:/i, `${key}: unsafe SVG reference`);
    } else if (path.endsWith(".woff2")) {
      assert.equal(readFileSync(file).subarray(0, 4).toString("utf8"), "wOF2", key);
    } else {
      assert.fail(`${key}: unsupported asset format: ${path}`);
    }
  }
});

test("bundled Geist fonts include the SIL Open Font License", () => {
  const license = readFileSync(join(PUBLIC_ROOT, "assets/fonts/OFL.txt"), "utf8");
  assert.match(license, /Copyright \d{4} The Geist Project Authors/);
  assert.match(license, /SIL OPEN FONT LICENSE Version 1\.1/);
});

test("local public assets use the documented cache lifetime", () => {
  const result = spawnSync(
    process.execPath,
    [
      "--input-type=module",
      "-e",
      `const { default: config } = await import("./next.config.mjs");
       process.stdout.write(JSON.stringify(await config.headers()));`,
    ],
    {
      cwd: new URL("../../", import.meta.url),
      encoding: "utf8",
      env: {
        NODE_ENV: "test",
        JWT_SECRET: "j".repeat(40),
        NEXT_PUBLIC_SITE_URL: "https://cabinet.example.com",
      },
    },
  );

  assert.equal(result.status, 0, result.stderr);
  const entries = JSON.parse(result.stdout) as Array<{
    source: string;
    headers: Array<{ key: string; value: string }>;
  }>;
  const assetEntry = entries.find((entry) => entry.source === "/assets/:path*");
  assert.ok(assetEntry, "missing /assets/:path* headers entry");
  assert.equal(
    assetEntry.headers.find((header) => header.key === "Cache-Control")?.value,
    "public, max-age=86400",
  );
});
