import type { NextResponse } from "next/server";
import { handleTelegramOAuthCallback } from "@/lib/telegram-oauth-callback";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  return handleTelegramOAuthCallback(request);
}
