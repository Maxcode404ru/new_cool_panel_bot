import { NextResponse } from "next/server";
import { BackendError, BackendUnreachableError, backendFetch } from "@/lib/api/client";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const revision = new URL(request.url).searchParams.get("revision");
  const revisionValue = Number(revision);
  if (!revision || !/^\d+$/.test(revision) || !Number.isSafeInteger(revisionValue) || revisionValue < 1) {
    return NextResponse.json({ error: "invalid_font_revision" }, {
      status: 400,
      headers: { "Cache-Control": "no-store" },
    });
  }

  try {
    const upstream = await backendFetch(`/branding/font?revision=${encodeURIComponent(revision)}`, { method: "GET" });
    if (!upstream.ok) {
      return NextResponse.json({ error: "brand_font_unavailable" }, {
        status: upstream.status,
        headers: { "Cache-Control": "no-store" },
      });
    }

    const contentType = upstream.headers.get("content-type")?.split(";", 1)[0].trim().toLowerCase();
    if (contentType !== "font/woff2") {
      return NextResponse.json({ error: "invalid_brand_font_response" }, {
        status: 502,
        headers: { "Cache-Control": "no-store" },
      });
    }

    return new Response(upstream.body, {
      status: 200,
      headers: {
        // The revision is part of the URL and changes on every font update.
        "Cache-Control": "public, max-age=31536000, immutable",
        "Content-Type": "font/woff2",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch (error) {
    const turnstileResponse = turnstileErrorResponse(error);
    if (turnstileResponse) return turnstileResponse;
    const status = error instanceof BackendError ? error.status : error instanceof BackendUnreachableError ? 503 : 502;
    return NextResponse.json({ error: "brand_font_unavailable" }, {
      status,
      headers: { "Cache-Control": "no-store" },
    });
  }
}
