import assert from "node:assert/strict";
import test from "node:test";
import {
  filterClientDisconnectRenderErrors,
  isClientDisconnectRenderError,
} from "./render-disconnect-log.ts";

function recordingLogger() {
  const calls: unknown[][] = [];
  return { calls, logger: { error: (...args: unknown[]) => void calls.push(args) } };
}

test("recognises only React's closed-destination error", () => {
  assert.equal(isClientDisconnectRenderError(new Error("The destination stream closed early.")), true);
  assert.equal(isClientDisconnectRenderError(new Error("The destination stream errored while writing data.")), false);
  assert.equal(isClientDisconnectRenderError("The destination stream closed early."), false);
  assert.equal(isClientDisconnectRenderError(null), false);
});

test("drops the Next.js log line for a client that left mid-render", () => {
  const { calls, logger } = recordingLogger();
  filterClientDisconnectRenderErrors(logger);

  const err = Object.assign(new Error("The destination stream closed early."), { digest: "3632024602" });
  logger.error("⨯", err);

  assert.deepEqual(calls, []);
});

test("passes every other error through unchanged", () => {
  const { calls, logger } = recordingLogger();
  filterClientDisconnectRenderErrors(logger);

  const err = new Error("backend exploded");
  logger.error("⨯", err);
  logger.error("plain message");

  assert.deepEqual(calls, [["⨯", err], ["plain message"]]);
});

test("installs the filter only once", () => {
  const { calls, logger } = recordingLogger();
  filterClientDisconnectRenderErrors(logger);
  const installed = logger.error;
  filterClientDisconnectRenderErrors(logger);

  assert.equal(logger.error, installed);
  logger.error("still logged");
  assert.deepEqual(calls, [["still logged"]]);
});
