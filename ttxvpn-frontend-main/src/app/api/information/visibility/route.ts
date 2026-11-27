import { NextResponse } from "next/server";
import { fetchPublicInformationVisibility } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    return NextResponse.json(await fetchPublicInformationVisibility(), {
      headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ error: "visibility_unavailable" }, { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
