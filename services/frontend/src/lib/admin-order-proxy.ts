import { NextResponse } from "next/server";
import { backendFetch, BackendError } from "@/lib/api/client";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

export async function adminOrderProxy(request: Request, kind: "squads" | "locations", method: "GET" | "PUT") {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  let body: string | undefined;
  if (method === "PUT") {
    try {
      const input = await request.json();
      if (!input || typeof input !== "object" || Array.isArray(input)) throw new Error();
      const keys = kind === "squads" ? ["expected_squad_ids", "squad_ids"] : ["squad_id", "expected_location_ids", "location_ids"];
      body = JSON.stringify(Object.fromEntries(keys.map((key) => [key, input[key]])));
    } catch { return NextResponse.json({ error: "invalid_body" }, { status: 400 }); }
  }
  try {
    const response = await backendFetch(`/admin/${kind}${method === "PUT" ? "/order" : ""}`, { method, token: auth.token, body, cache: "no-store" });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const allowed = ["stale_squad_order", "invalid_squad_order", "stale_location_order", "invalid_location_order"];
      const code = allowed.includes(payload?.detail) ? payload.detail : response.status === 422 && Array.isArray(payload?.detail) ? `invalid_${kind === "squads" ? "squad" : "location"}_order` : "order_failed";
      return NextResponse.json({ error: code }, { status: response.status });
    }
    return NextResponse.json(await response.json());
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    return NextResponse.json({ error: "order_failed" }, { status: error instanceof BackendError ? error.status : 503 });
  }
}
