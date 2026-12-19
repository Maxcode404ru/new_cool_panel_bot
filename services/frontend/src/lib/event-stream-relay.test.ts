import assert from "node:assert/strict";
import test from "node:test";
import {
  closeActiveEventStreams,
  EVENT_STREAM_HEADERS,
  eventStreamResponse,
  relayEventStream,
} from "./event-stream-relay.ts";

const encoder = new TextEncoder();
const decoder = new TextDecoder();

async function readAll(stream: ReadableStream<Uint8Array>): Promise<string> {
  let text = "";
  for await (const chunk of stream) text += decoder.decode(chunk, { stream: true });
  return text + decoder.decode();
}

test("relays backend events and ends when the backend stream ends", async () => {
  const upstream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode("event: connected\ndata: {}\n\n"));
      controller.enqueue(encoder.encode(": keep-alive\n\n"));
      controller.close();
    },
  });

  assert.equal(await readAll(relayEventStream(upstream)), "event: connected\ndata: {}\n\n: keep-alive\n\n");
});

test("ends the browser stream cleanly when the backend connection is reset", async () => {
  let sent = false;
  const upstream = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (!sent) {
        sent = true;
        controller.enqueue(encoder.encode("event: connected\ndata: {}\n\n"));
        return;
      }
      controller.error(new TypeError("terminated", { cause: Object.assign(new Error("read ECONNRESET"), { code: "ECONNRESET" }) }));
    },
  });

  assert.equal(await readAll(relayEventStream(upstream)), "event: connected\ndata: {}\n\n");
});

test("cancels the backend read when the browser disconnects", async () => {
  let cancelReason: unknown = null;
  const upstream = new ReadableStream<Uint8Array>({
    pull(controller) {
      controller.enqueue(encoder.encode(": keep-alive\n\n"));
    },
    cancel(reason) {
      cancelReason = reason;
    },
  });

  const reader = relayEventStream(upstream).getReader();
  await reader.read();
  await reader.cancel("client closed");

  assert.equal(cancelReason, "client closed");
});

test("ends open streams on shutdown so the server can close its connections", async () => {
  let upstreamCancelled = false;
  const upstream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode("event: connected\ndata: {}\n\n"));
    },
    cancel() {
      upstreamCancelled = true;
    },
  });

  const body = readAll(relayEventStream(upstream));
  await new Promise((resolve) => setTimeout(resolve, 10));
  closeActiveEventStreams();

  assert.equal(await body, "event: connected\ndata: {}\n\n");
  assert.equal(upstreamCancelled, true);
});

test("builds an unbuffered event-stream response", () => {
  const response = eventStreamResponse(new ReadableStream<Uint8Array>());

  for (const [name, value] of Object.entries(EVENT_STREAM_HEADERS)) {
    assert.equal(response.headers.get(name), value);
  }
});
