export const EVENT_STREAM_HEADERS = {
  "Content-Type": "text/event-stream",
  "Cache-Control": "no-cache, no-transform",
  Connection: "keep-alive",
  "X-Accel-Buffering": "no",
} as const;

const activeStreams = new Set<() => void>();
let shutdownHookInstalled = false;

/**
 * Ends every open browser event stream. Next.js stops on SIGTERM only after
 * all HTTP connections finish, and an SSE response never finishes by itself,
 * so without this a container stop waits for Docker's SIGKILL.
 */
export function closeActiveEventStreams(): void {
  for (const close of [...activeStreams]) close();
}

// Only joins a graceful handler that already exists (the Next.js server's):
// a lone listener would replace Node's default exit-on-signal behaviour.
function installShutdownHook(): void {
  if (shutdownHookInstalled || typeof process === "undefined" || typeof process.once !== "function") return;
  shutdownHookInstalled = true;
  for (const signal of ["SIGTERM", "SIGINT"] as const) {
    if (process.listenerCount(signal) > 0) process.once(signal, closeActiveEventStreams);
  }
}

/**
 * Relays a backend SSE body to the browser. A backend stream that is cut
 * mid-response (backend restart, reset socket) ends the browser stream
 * cleanly instead of erroring the pipe, so EventSource simply reconnects and
 * Next.js does not log `failed to pipe response`. Cancelling the browser side
 * cancels the backend read.
 */
export function relayEventStream(upstream: ReadableStream<Uint8Array>): ReadableStream<Uint8Array> {
  const reader = upstream.getReader();
  let finished = false;
  let close: () => void = () => {};

  installShutdownHook();

  return new ReadableStream<Uint8Array>({
    start(controller) {
      close = () => {
        if (finished) return;
        finished = true;
        activeStreams.delete(close);
        reader.cancel().catch(() => {});
        controller.close();
      };
      activeStreams.add(close);
    },
    async pull(controller) {
      if (finished) return;
      try {
        const { done, value } = await reader.read();
        if (finished) return;
        if (done) {
          close();
          return;
        }
        controller.enqueue(value);
      } catch {
        close();
      }
    },
    async cancel(reason) {
      if (finished) return;
      finished = true;
      activeStreams.delete(close);
      await reader.cancel(reason).catch(() => {});
    },
  });
}

export function eventStreamResponse(upstream: ReadableStream<Uint8Array>): Response {
  return new Response(relayEventStream(upstream), { headers: EVENT_STREAM_HEADERS });
}
