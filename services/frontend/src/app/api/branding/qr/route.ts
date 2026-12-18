import { NextResponse } from "next/server";
import { BackendError, BackendUnreachableError, backendFetch } from "@/lib/api/client";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { BRANDED_QR_MAX_DATA_LENGTH, isPngContentType } from "@/lib/qr-code";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const data = params.get("data");
  const theme = params.get("theme");
  if (theme !== null && !["light", "dark", "auto"].includes(theme)) {
    return NextResponse.json({ error: "invalid_qr_theme" }, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  if (!data || data.length > BRANDED_QR_MAX_DATA_LENGTH) {
    return NextResponse.json({ error: "invalid_qr_data" }, {
      status: 400,
      headers: { "Cache-Control": "no-store" },
    });
  }

  try {
    const upstream = await backendFetch(`/branding/qr?data=${encodeURIComponent(data)}${theme ? `&theme=${theme}` : ""}`, { method: "GET" });
    if (!upstream.ok) {
      return NextResponse.json({ error: "branded_qr_unavailable" }, {
        status: upstream.status,
        headers: { "Cache-Control": "no-store" },
      });
    }
    if (!isPngContentType(upstream.headers.get("content-type"))) {
      return NextResponse.json({ error: "invalid_branded_qr_response" }, {
        status: 502,
        headers: { "Cache-Control": "no-store" },
      });
    }

    return new Response(upstream.body, {
      status: 200,
      headers: {
        "Cache-Control": "no-store",
        "Content-Type": "image/png",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
    return NextResponse.json({ error: "branded_qr_unavailable" }, {
      status,
      headers: { "Cache-Control": "no-store" },
    });
  }
}
