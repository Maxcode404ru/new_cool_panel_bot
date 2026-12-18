const INTERNAL_ORIGIN = "https://twentur.internal";
const DEFAULT_NEXT_PATH = "/dashboard";
const MAX_NEXT_PATH_LENGTH = 512;

/**
 * Keep post-login destinations same-origin and browser-relative.
 *
 * This is shared by the login page and proxy because a Telegram Mini App can
 * arrive at /login directly (support button) or through the protected-route
 * redirect (older support buttons). Never allow an absolute or protocol-
 * relative value to become a redirect target.
 */
export function sanitizeNextPath(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//")) {
    return DEFAULT_NEXT_PATH;
  }

  try {
    const url = new URL(next, INTERNAL_ORIGIN);
    if (
      url.origin !== INTERNAL_ORIGIN
      || url.pathname === "/login"
      || url.pathname.startsWith("//")
    ) {
      return DEFAULT_NEXT_PATH;
    }
    const path = `${url.pathname}${url.search}`;
    return path.length <= MAX_NEXT_PATH_LENGTH ? path : DEFAULT_NEXT_PATH;
  } catch {
    return DEFAULT_NEXT_PATH;
  }
}
