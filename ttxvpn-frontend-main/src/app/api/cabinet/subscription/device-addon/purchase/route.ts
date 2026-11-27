import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { purchaseDeviceAddon, BackendError } from "@/lib/api";
import { requireSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  let body: { quantity?: unknown };
  try {
    body = await request.json();
  } catch {
    body = {};
  }
  const quantity = body.quantity === undefined ? 1 : body.quantity;
  if (typeof quantity !== "number" || !Number.isInteger(quantity) || quantity < 1 || quantity > 20) {
    return NextResponse.json({ error: "invalid_body" }, { status: 400 });
  }

  try {
    const result = await purchaseDeviceAddon(token, quantity);
    return NextResponse.json(result);
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError ? err.detail : undefined;
    return NextResponse.json({ error: "purchase_failed", detail }, { status });
  }
}
