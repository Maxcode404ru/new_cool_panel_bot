import { NextResponse } from "next/server";
import { fetchPublicMaintenance } from "@/lib/api";
import { DEFAULT_LOCALE, isValidLocale } from "@/lib/i18n";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const langParam = new URL(request.url).searchParams.get("lang") ?? DEFAULT_LOCALE;
  const lang = isValidLocale(langParam) ? langParam : DEFAULT_LOCALE;
  try {
    return NextResponse.json(await fetchPublicMaintenance(lang), {
      headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ error: "maintenance_unavailable" }, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
