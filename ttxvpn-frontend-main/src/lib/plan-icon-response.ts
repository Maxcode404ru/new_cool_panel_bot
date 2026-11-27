import { parseRetryAfterSeconds, retryAfterHeaders } from "./response-status.ts";

const IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp", "image/gif"]);
const NO_STORE = "private, no-store";
// Each `icon_revision` names one stored image, so a versioned URL never changes.
const VERSIONED_CACHE = "private, max-age=31536000, immutable";

/** Whether an icon URL carries a positive `?v=` revision. */
export function isVersionedPlanIconUrl(url: string): boolean {
  const raw = new URL(url).searchParams.get("v");
  return raw !== null && /^[1-9][0-9]*$/.test(raw) && Number.isSafeInteger(Number(raw));
}

/**
 * Relay stored image bytes while excluding upstream cookies and redirects.
 * Only a successful versioned response may be cached by the browser.
 */
export async function planIconResponse(response: Response, versioned = false): Promise<Response> {
  const headers = { "Cache-Control": NO_STORE, "X-Content-Type-Options": "nosniff" };
  if (!response.ok) {
    await response.body?.cancel();
    return new Response(null, {
      status: response.status >= 400 && response.status < 500 ? response.status : 502,
      headers: { ...headers, ...retryAfterHeaders(parseRetryAfterSeconds(response.headers.get("retry-after"))) },
    });
  }

  const contentType = response.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
  if (!contentType || !IMAGE_TYPES.has(contentType)) {
    await response.body?.cancel();
    return new Response(null, { status: 502, headers });
  }
  return new Response(response.body, {
    headers: { ...headers, "Cache-Control": versioned ? VERSIONED_CACHE : NO_STORE, "Content-Type": contentType },
  });
}
