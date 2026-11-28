import { NextResponse } from "next/server";
import { backendFetch } from "@/lib/api/client";
import { requireAdminSession } from "@/lib/route-guard";

export async function POST() {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;

  try {
    const response = await backendFetch("/admin/payment-providers/rollypay/sandbox-invoice", {
      method: "POST", token: auth.token,
    });
    if (!response.ok) return NextResponse.json({ error: "sandbox_invoice_failed" }, { status: response.status });
    return NextResponse.json(await response.json());
  } catch {
    return NextResponse.json({ error: "sandbox_invoice_failed" }, { status: 502 });
  }
}
