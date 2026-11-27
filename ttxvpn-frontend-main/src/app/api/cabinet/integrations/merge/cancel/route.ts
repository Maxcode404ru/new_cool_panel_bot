import { NextResponse } from "next/server";
import { requireSession } from "@/lib/route-guard";
import { MERGE_CHALLENGE_COOKIE } from "@/lib/merge-challenge";

export const dynamic = "force-dynamic";

export async function POST() {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;

  const response = NextResponse.json({ ok: true });
  response.cookies.delete(MERGE_CHALLENGE_COOKIE);
  return response;
}
