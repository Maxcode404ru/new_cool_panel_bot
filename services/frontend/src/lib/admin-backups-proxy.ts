import { NextResponse } from "next/server";
import { backendFetch, BackendError, BackendUnreachableError } from "@/lib/api/client";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { backupErrorCode } from "@/lib/admin-backup-errors";

async function errorFromBackend(response: Response): Promise<NextResponse> {
  const payload = await response.json().catch(() => null);
  return NextResponse.json(
    { error: backupErrorCode(response.status, payload?.detail) },
    { status: response.status },
  );
}

function proxyFailure(error: unknown): NextResponse | null {
  const challenge = turnstileErrorResponse(error);
  if (challenge) return challenge;
  if (error instanceof BackendError) {
    return NextResponse.json({ error: backupErrorCode(error.status, error.detail) }, { status: error.status });
  }
  if (error instanceof BackendUnreachableError) {
    return NextResponse.json({ error: "unavailable_error" }, { status: 503 });
  }
  return null;
}

function filterQuery(request: Request, allowed: string[]): string {
  const source = new URL(request.url).searchParams;
  const target = new URLSearchParams();
  for (const key of allowed) {
    const value = source.get(key);
    if (value !== null) target.set(key, value);
  }
  const query = target.toString();
  return query ? `?${query}` : "";
}

function pickBody(input: unknown, allowedKeys: string[]): string {
  if (!input || typeof input !== "object" || Array.isArray(input)) throw new Error("invalid_body");
  return JSON.stringify(Object.fromEntries(
    Object.entries(input).filter(([key]) => allowedKeys.includes(key)),
  ));
}

async function forward(
  token: string,
  method: "GET" | "POST" | "PATCH" | "DELETE",
  path: string,
  body?: string,
): Promise<Response> {
  try {
    const response = await backendFetch(`/admin/backups${path}`, { method, token, body });
    if (!response.ok) return errorFromBackend(response);
    if (response.status === 204) return new Response(null, { status: 204 });
    return NextResponse.json(await response.json(), { status: response.status });
  } catch (error) {
    const failure = proxyFailure(error);
    if (failure) return failure;
    return NextResponse.json({ error: "request_failed" }, { status: 502 });
  }
}

export async function backupJsonProxy(
  request: Request,
  method: "GET" | "POST" | "PATCH" | "DELETE",
  path: string,
  allowedKeys?: string[],
): Promise<Response> {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  let body: string | undefined;
  if (allowedKeys) {
    try {
      body = pickBody(await request.json(), allowedKeys);
    } catch {
      return NextResponse.json({ error: "invalid_body" }, { status: 400 });
    }
  }
  return forward(auth.token, method, path, body);
}

export async function backupQueryProxy(
  request: Request,
  method: "GET" | "DELETE",
  path: string,
  allowedQuery: string[],
): Promise<Response> {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  return forward(auth.token, method, `${path}${filterQuery(request, allowedQuery)}`);
}

const FILE_NAME = /^[A-Za-z0-9._-]{1,180}$/;

export async function backupDownloadProxy(
  request: Request,
  method: "GET" | "DELETE",
  filename: string,
): Promise<Response> {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  if (!FILE_NAME.test(filename) || filename === "." || filename === "..") {
    return NextResponse.json({ error: "backup_file_not_found" }, { status: 404 });
  }

  const query = filterQuery(request, ["storage_id"]);
  const path = `/files/${encodeURIComponent(filename)}${query}`;
  try {
    const response = await backendFetch(`/admin/backups${path}`, { method, token: auth.token });
    if (!response.ok) return errorFromBackend(response);
    if (method === "DELETE") return new Response(null, { status: 204 });
    return new NextResponse(response.body, {
      status: response.status,
      headers: {
        "Content-Type": response.headers.get("content-type") ?? "application/octet-stream",
        "Content-Disposition": response.headers.get("content-disposition") ?? `attachment; filename="${filename}"`,
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch (error) {
    const failure = proxyFailure(error);
    if (failure) return failure;
    return NextResponse.json({ error: "request_failed" }, { status: 502 });
  }
}
