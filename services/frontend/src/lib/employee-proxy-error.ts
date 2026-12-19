import { NextResponse } from "next/server";
import { BackendError } from "@/lib/api";
import { mapEmployeeProxyError } from "@/lib/admin-employees";

/**
 * Re-wraps a backend employee error for the browser: the backend status is
 * preserved and only a detail the UI knows how to render is forwarded.
 */
export function employeeProxyError(err: unknown, fallback: string): NextResponse {
  if (!(err instanceof BackendError)) {
    return NextResponse.json({ error: fallback }, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
  const mapped = mapEmployeeProxyError(err.status, err.detail);
  return NextResponse.json(
    { error: fallback, ...(mapped.detail ? { detail: mapped.detail } : {}) },
    { status: mapped.status, headers: { "Cache-Control": "no-store" } },
  );
}
