import { NextResponse } from "next/server";
import { errorNumberHeaders } from "@/lib/api/client";

/** JSON error response that preserves the backend error number when available. */
export function apiErrorResponse(
  error: unknown,
  body: unknown,
  init: ResponseInit = {}
): NextResponse {
  const headers = new Headers(init.headers);
  const extra = errorNumberHeaders(error);
  if (extra) {
    for (const [name, value] of Object.entries(extra)) headers.set(name, value);
  }
  headers.set("Cache-Control", headers.get("Cache-Control") ?? "no-store");
  return NextResponse.json(body, { ...init, headers });
}
