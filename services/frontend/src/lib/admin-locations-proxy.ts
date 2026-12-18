import { NextResponse } from "next/server";
import { backendFetch, BackendError } from "@/lib/api/client";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

const errors = new Set(["location_not_found", "duplicate_location", "unknown_flag_code", "invalid_location_name", "invalid_squad_id", "invalid_location_sort_order", "flag_not_found"]);
export async function locationsProxy(request: Request, method: "GET" | "POST" | "PATCH" | "DELETE", id?: string) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  if (id !== undefined && !/^[1-9]\d*$/.test(id)) return NextResponse.json({ error: "location_not_found" }, { status: 404 });
  let body: string | undefined;
  if (method === "POST" || method === "PATCH") {
    try {
      const input = await request.json();
      if (!input || typeof input !== "object" || Array.isArray(input)) throw new Error();
      const allowed = ["squad_id", "name", "country_code", "sort_order"];
      body = JSON.stringify(Object.fromEntries(Object.entries(input).filter(([key]) => allowed.includes(key))));
    } catch { return NextResponse.json({ error: "invalid_body" }, { status: 400 }); }
  }
  try {
    const response = await backendFetch(`/admin/locations${id ? `/${id}` : ""}`, { method, token: auth.token, body });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const detail = payload?.detail;
      let code = typeof detail === "string" && errors.has(detail) ? detail : "save_failed";
      if (response.status === 422 && Array.isArray(detail)) {
        const field = detail[0]?.loc?.at(-1);
        const fieldErrors: Record<string, string> = { name: "invalid_location_name", squad_id: "invalid_squad_id", country_code: "unknown_flag_code", sort_order: "invalid_location_sort_order" };
        if (typeof field === "string" && field in fieldErrors) code = fieldErrors[field];
      }
      return NextResponse.json({ error: code }, { status: response.status });
    }
    if (response.status === 204) return new Response(null, { status: 204 });
    return NextResponse.json(await response.json(), { status: response.status });
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    return NextResponse.json({ error: "save_failed" }, { status: error instanceof BackendError ? error.status : 503 });
  }
}
