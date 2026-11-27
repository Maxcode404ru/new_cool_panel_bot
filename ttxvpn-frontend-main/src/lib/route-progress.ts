/** Completes a started bar when no route change arrives (cancelled or failed navigation). */
export const ROUTE_PROGRESS_SAFETY_MS = 15_000;

/**
 * Whether a click on an internal link starts the route progress bar. A link
 * to the current path and query (hash-only links included) never changes the
 * route key, so starting the bar there would leave it stuck below 100%.
 */
export function shouldStartRouteProgress(href: string | null, currentHref: string): boolean {
  if (!href || !href.startsWith("/") || href.startsWith("//")) return false;

  let current: URL;
  let target: URL;
  try {
    current = new URL(currentHref);
    target = new URL(href, current);
  } catch {
    return false;
  }

  if (target.origin !== current.origin) return false;
  return target.pathname !== current.pathname || target.search !== current.search;
}
