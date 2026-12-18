import { backendFetch } from "@/lib/api/client";

export const dynamic = "force-dynamic";
export async function GET(_request: Request, { params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  if (!/^[a-z]{2}(?:-[a-z0-9]{1,3})?\.svg$/.test(code)) return Response.json({ detail: "flag_not_found" }, { status: 404 });
  try {
    const upstream = await backendFetch(`/flags/${code}`, { method: "GET" });
    if (!upstream.ok) return Response.json({ detail: "flag_not_found" }, { status: upstream.status });
    if (upstream.headers.get("content-type")?.split(";")[0].trim() !== "image/svg+xml") return Response.json({ error: "invalid_flag" }, { status: 502 });
    return new Response(upstream.body, { headers: {
      "Content-Type": "image/svg+xml", "Cache-Control": upstream.headers.get("cache-control") ?? "no-store",
      "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox",
    } });
  } catch { return Response.json({ error: "flags_unavailable" }, { status: 503 }); }
}
