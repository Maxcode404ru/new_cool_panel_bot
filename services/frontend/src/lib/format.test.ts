import assert from "node:assert/strict";
import test from "node:test";
import { formatDays, formatNewsDateTime } from "./format.ts";

test("formatDays uses Russian plural forms and English singular/plural", () => {
  assert.equal(formatDays(1, "ru"), "1 день");
  assert.equal(formatDays(3, "ru"), "3 дня");
  assert.equal(formatDays(30, "ru"), "30 дней");
  assert.equal(formatDays(1, "en"), "1 day");
  assert.equal(formatDays(30, "en"), "30 days");
});

test("formatNewsDateTime uses the required local news format", () => {
  const iso = "2026-09-13T07:00:00.000Z";
  const date = new Date(iso);
  const pad = (value: number) => String(value).padStart(2, "0");
  assert.equal(
    formatNewsDateTime(iso),
    `${pad(date.getHours())}:${pad(date.getMinutes())} | ${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()}`,
  );
});
