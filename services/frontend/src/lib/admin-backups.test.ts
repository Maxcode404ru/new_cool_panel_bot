import assert from "node:assert/strict";
import test from "node:test";
import {
  BACKUP_SECTIONS,
  backupFileDownloadPath,
  followBackupFileCursor,
  generateBackupPassword,
  isValidBackupTime,
  parseBackupCompression,
  parseBackupRetention,
  parseBackupSection,
  resolveBackupDraft,
} from "./admin-backups.ts";
import type { AdminBackupFilePage } from "./api/admin-backups.ts";

test("backup sections default to storage and accept every known section", () => {
  assert.equal(BACKUP_SECTIONS[0], "storage");
  assert.equal(parseBackupSection(undefined), "storage");
  assert.equal(parseBackupSection(null), "storage");
  assert.equal(parseBackupSection("unknown"), "storage");
  for (const section of BACKUP_SECTIONS) assert.equal(parseBackupSection(section), section);
});

test("backup time accepts only a 24-hour HH:MM value", () => {
  assert.equal(isValidBackupTime("00:00"), true);
  assert.equal(isValidBackupTime("04:00"), true);
  assert.equal(isValidBackupTime(" 23:59 "), true);
  assert.equal(isValidBackupTime("24:00"), false);
  assert.equal(isValidBackupTime("4:00"), false);
  assert.equal(isValidBackupTime("04:60"), false);
  assert.equal(isValidBackupTime(""), false);
});

test("retention allows zero as unlimited and rejects invalid bounds", () => {
  assert.equal(parseBackupRetention("0"), 0);
  assert.equal(parseBackupRetention("36500"), 36500);
  assert.equal(parseBackupRetention("3"), 3);
  assert.equal(parseBackupRetention("-1"), null);
  assert.equal(parseBackupRetention("36501"), null);
  assert.equal(parseBackupRetention("3.5"), null);
  assert.equal(parseBackupRetention(""), null);
});

test("compression accepts the backend range 0..9", () => {
  assert.equal(parseBackupCompression("0"), 0);
  assert.equal(parseBackupCompression("9"), 9);
  assert.equal(parseBackupCompression("6"), 6);
  assert.equal(parseBackupCompression("10"), null);
  assert.equal(parseBackupCompression("-1"), null);
  assert.equal(parseBackupCompression("max"), null);
});

test("untouched integration drafts accept late-loaded settings without erasing edits", () => {
  assert.equal(resolveBackupDraft("", "7", false), "7");
  assert.equal(resolveBackupDraft("", "", false), "");
  assert.equal(resolveBackupDraft("-1001:42", "7", true), "-1001:42");
  assert.equal(resolveBackupDraft("", "7", true), "");
});

test("generated backup passwords use at least 32 random bytes", () => {
  const first = generateBackupPassword();
  const second = generateBackupPassword();
  assert.match(first, /^[0-9a-f]{64}$/);
  assert.match(second, /^[0-9a-f]{64}$/);
  assert.notEqual(first, second);
  assert.throws(() => generateBackupPassword(31), /at least 32/);
});

test("file pagination follows empty cursor pages until content or the end", async () => {
  const calls: (string | null)[] = [];
  const pages = new Map<string | null, AdminBackupFilePage>([
    [null, { items: [], next_cursor: "cursor-1" }],
    ["cursor-1", { items: [], next_cursor: "cursor-2" }],
    ["cursor-2", {
      items: [{ filename: "recovery_1.7z", kind: "recovery", size: 10, created_at: "2026-12-11T00:00:00Z" }],
      next_cursor: "cursor-3",
    }],
  ]);
  const page = await followBackupFileCursor(async (cursor) => {
    calls.push(cursor);
    return pages.get(cursor) ?? { items: [], next_cursor: null };
  });
  assert.deepEqual(calls, [null, "cursor-1", "cursor-2"]);
  assert.equal(page.items[0]?.filename, "recovery_1.7z");
  assert.equal(page.next_cursor, "cursor-3");
});

test("file pagination stops at the end and on a repeated cursor", async () => {
  const end = await followBackupFileCursor(async () => ({ items: [], next_cursor: null }));
  assert.deepEqual(end, { items: [], next_cursor: null });

  const repeated = await followBackupFileCursor(async (cursor) => ({
    items: [],
    next_cursor: cursor === "loop" ? "loop" : "loop",
  }));
  assert.equal(repeated.next_cursor, "loop");
});

test("download paths keep the filename and optional storage scope", () => {
  assert.equal(backupFileDownloadPath("recovery_1.7z"), "/api/cabinet/admin/backups/files/recovery_1.7z");
  assert.equal(
    backupFileDownloadPath("logs_1 tar.gz", 7),
    "/api/cabinet/admin/backups/files/logs_1%20tar.gz?storage_id=7",
  );
});
