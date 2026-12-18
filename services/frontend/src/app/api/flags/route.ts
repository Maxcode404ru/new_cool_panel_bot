import { backendFetch } from "@/lib/api/client";

export const dynamic = "force-dynamic";
export async function GET() {
  try {
    const response = await backendFetch("/flags", { method: "GET" });
    return new Response(response.body, { status: response.status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ error: "flags_unavailable" }, { status: 503 });
  }
}
