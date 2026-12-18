import type { NextResponse } from "next/server";
import { handleTelegramLoginInit } from "@/lib/telegram-login-init";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<NextResponse> {
  return handleTelegramLoginInit(request);
}
