import assert from "node:assert/strict";
import test from "node:test";
import { formatAdminDiskUsage } from "./admin-disk-usage.ts";

test("disk usage displays used space followed by free space", () => {
  assert.equal(formatAdminDiskUsage(250 * 1024 ** 3, 750 * 1024 ** 3), "250.0 GB / 750.0 GB");
  assert.equal(formatAdminDiskUsage(1024 ** 4, 0), "1.0 TB / 0 MB");
});

test("disk usage is unavailable when either backend field is missing or null", () => {
  assert.equal(formatAdminDiskUsage(undefined, undefined), null);
  assert.equal(formatAdminDiskUsage(null, 1024), null);
  assert.equal(formatAdminDiskUsage(1024, null), null);
});

test("disk usage rejects invalid values instead of displaying misleading space", () => {
  assert.equal(formatAdminDiskUsage(-1, 1024), null);
  assert.equal(formatAdminDiskUsage(1024, Number.NaN), null);
  assert.equal(formatAdminDiskUsage(Number.POSITIVE_INFINITY, 1024), null);
  assert.equal(formatAdminDiskUsage("1024", 1024), null);
});
