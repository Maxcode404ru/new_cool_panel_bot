import assert from "node:assert/strict";
import test from "node:test";
import { formatNewsDateTime } from "./format.ts";

test("formatNewsDateTime uses the required local news format", () => {
  const iso = "2026-09-13T07:00:00.000Z";
  const date = new Date(iso);
  const pad = (value: number) => String(value).padStart(2, "0");
  assert.equal(
    formatNewsDateTime(iso),
    `${pad(date.getHours())}:${pad(date.getMinutes())} | ${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()}`,
  );
});
