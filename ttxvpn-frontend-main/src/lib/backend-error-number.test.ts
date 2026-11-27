import assert from "node:assert/strict";
import test from "node:test";
import {
  boxErrorDetail,
  readErrorNumber,
  unboxErrorDetail,
} from "./api/error-number-context.ts";

test("reads only stable E#### backend error numbers", () => {
  assert.equal(readErrorNumber(new Headers({ "X-Error-Number": "E6002" })), "E6002");
  assert.equal(readErrorNumber(new Headers({ "X-Error-Number": " E9004 " })), "E9004");
  assert.equal(readErrorNumber(new Headers({ "X-Error-Number": "e6002" })), null);
  assert.equal(readErrorNumber(new Headers({ "X-Error-Number": "E60022" })), null);
  assert.equal(readErrorNumber(new Headers()), null);
});

test("the error detail box keeps the parsed detail and number together", () => {
  const detail = { detail: "abuse_alert_not_found" };
  const boxed = boxErrorDetail(detail, new Headers({ "X-Error-Number": "E6001" }));
  const unboxed = unboxErrorDetail(boxed);
  assert.equal(unboxed.detail, detail);
  assert.equal(unboxed.errorNumber, "E6001");
});

test("the error detail box is unchanged without a valid number", () => {
  assert.equal(boxErrorDetail("plain detail", new Headers()), "plain detail");
  assert.equal(boxErrorDetail("plain detail", new Headers({ "X-Error-Number": "invalid" })), "plain detail");
  assert.deepEqual(unboxErrorDetail("plain detail"), { detail: "plain detail", errorNumber: null });
});

test("separate bundled copies of the module recognize the same detail box", async () => {
  const load = (copy: string) =>
    import(new URL(`./api/error-number-context.ts?copy=${copy}`, import.meta.url).href);
  const writer = await load("writer");
  const reader = await load("reader");
  const boxed = writer.boxErrorDetail("detail", new Headers({ "X-Error-Number": "E6003" }));
  assert.deepEqual(reader.unboxErrorDetail(boxed), { detail: "detail", errorNumber: "E6003" });
});
