// React's pipeable renderer reports a consumer that goes away mid-render with
// this plain Error. Next.js 16.3 renders through Node streams and only treats
// errors named `AbortError` as a closed response, so every RSC request the
// browser cancels (client navigation, prefetch, closing the Mini App) while
// the page still waits on the backend is logged as a server error.
const CLIENT_DISCONNECT_MESSAGE = "The destination stream closed early.";

const INSTALLED = Symbol.for("twentur.renderDisconnectLogFilter");

type ErrorLogger = { error: (...args: unknown[]) => void };

export function isClientDisconnectRenderError(value: unknown): boolean {
  return value instanceof Error && value.message === CLIENT_DISCONNECT_MESSAGE;
}

/**
 * Drops Next.js' `⨯ Error: The destination stream closed early.` log lines.
 * The request was already abandoned by the client, so there is nothing to
 * report; every other error is passed through unchanged.
 */
export function filterClientDisconnectRenderErrors(logger: ErrorLogger = console): void {
  const target = logger as ErrorLogger & { [INSTALLED]?: true };
  if (target[INSTALLED]) return;
  target[INSTALLED] = true;

  const original = target.error;
  target.error = function (this: unknown, ...args: unknown[]) {
    if (args.some(isClientDisconnectRenderError)) return;
    original.apply(this, args);
  };
}
