interface RequestLike {
  method: string;
  headers: { get(name: string): string | null };
}

export function isServerActionRequest(request: RequestLike): boolean {
  return request.method === "POST" && request.headers.get("next-action") !== null;
}

/**
 * Next.js treats urlencoded and multipart POSTs to App Router pages as
 * possible Server Actions even without the Next-Action header. The project
 * defines no Server Actions, and all legitimate form/multipart mutations use
 * `/api/**`, so page form posts are rejected before the page action handler.
 */
export function isPageFormPost(request: RequestLike, pathname: string): boolean {
  if (request.method !== "POST") return false;
  if (pathname === "/api" || pathname.startsWith("/api/")) return false;
  const contentType = request.headers.get("content-type")?.split(";", 1)[0]?.trim().toLowerCase() ?? "";
  return contentType === "application/x-www-form-urlencoded" || contentType === "multipart/form-data";
}
