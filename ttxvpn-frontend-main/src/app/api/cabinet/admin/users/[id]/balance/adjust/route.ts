import { NextResponse } from "next/server";
import { adjustAdminUserBalance, BackendError, type AdminUserBalanceAdjustment } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

export const dynamic = "force-dynamic";

function parseAdjustment(value: unknown): AdminUserBalanceAdjustment | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const body = value as Record<string, unknown>;
  if (body.mode !== "add" && body.mode !== "deduct" && body.mode !== "set") return null;
  if (typeof body.amount !== "string" || !/^\d{1,10}(?:\.\d{1,2})?$/.test(body.amount)) return null;
  const amount = Number(body.amount);
  if (!Number.isFinite(amount) || amount < 0 || (body.mode !== "set" && amount === 0)) return null;
  if (body.comment !== undefined && body.comment !== null && typeof body.comment !== "string") return null;
  const comment = typeof body.comment === "string" ? body.comment.trim() : null;
  if (comment && comment.length > 500) return null;
  return { mode: body.mode, amount: body.amount, comment: comment || null };
}

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  const id = Number((await params).id);
  if (!Number.isSafeInteger(id) || id <= 0) return NextResponse.json({ error: "invalid_id" }, { status: 400 });

  const body = await request.json().catch(() => null);
  const input = parseAdjustment(body);
  if (!input) return NextResponse.json({ error: "invalid_balance_adjustment" }, { status: 400 });

  try {
    const result = await adjustAdminUserBalance(auth.token, id, input);
    return NextResponse.json(result, { headers: { "Cache-Control": "private, no-store" } });
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    const code = error instanceof BackendError ? error.status : 502;
    return NextResponse.json({ error: "balance_adjustment_failed" }, { status: code });
  }
}
