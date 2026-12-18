import assert from "node:assert/strict";
import test from "node:test";
import {
  WarningBuffer,
  sanitizeWarningText,
  warningPayload,
} from "./frontend-log-report.ts";

test("frontend warning text drops control characters and credential-shaped values", () => {
  assert.equal(
    sanitizeWarningText("request failed\nAuthorization: Bearer abc.def.ghi\n?token=secret&page=1"),
    "request failed Authorization: Bearer [redacted] ?token=[redacted]&page=1",
  );
  assert.equal(sanitizeWarningText("api_key=private-value session=abc"), "api_key=[redacted] session=[redacted]");
  assert.equal(
    sanitizeWarningText('upstream {"token":"secret-value","page":1}'),
    'upstream {"token":"[redacted]","page":1}',
  );
  assert.equal(sanitizeWarningText(""), "");
  assert.equal(sanitizeWarningText(null), "");
});

test("warning payload is warning-only and keeps the existing service field", () => {
  const payload = warningPayload(
    [{ text: "backend temporarily unavailable", createdAt: "2026-11-13T09:00:00.000Z" }],
    2,
  );
  assert.equal(payload.service, "frontend");
  assert.deepEqual(payload.warning_counts, { console: 1 });
  assert.deepEqual(payload.warnings, ["backend temporarily unavailable"]);
  assert.equal(payload.dropped_lines, 2);
  assert.equal(Object.hasOwn(payload, "lines"), false);
  assert.equal(Object.hasOwn(payload, "counts"), false);
});

test("warning buffer keeps oldest lines counted when its capacity is exceeded", () => {
  const buffer = new WarningBuffer();
  for (let index = 0; index < 5_001; index += 1) buffer.add(`line ${index}`);
  const snapshot = buffer.snapshot();
  assert.equal(snapshot.warnings.length, 5_000);
  assert.equal(snapshot.warnings[0].text, "line 1");
  assert.equal(snapshot.warnings[4_999].text, "line 5000");
  assert.equal(snapshot.dropped, 1);
});
