import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchInformationMedia, BackendError } from "@/lib/api";
import { parsePositiveIntegerId } from "@/lib/route-params";
import { getRequestSession } from "@/lib/require-session";

export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id: idParam } = await params;
  const id = parsePositiveIntegerId(idParam);
  if (id === null) {
    return NextResponse.json(
      { error: "invalid_id" },
      { status: 400, headers: { "Cache-Control": "private, no-store" } },
    );
  }

  const session = await getRequestSession();
  if (!session) {
    return NextResponse.json(
      { error: "unauthorized" },
      { status: 401, headers: { "Cache-Control": "private, no-store" } },
    );
  }

  try {
    const backendRes = await fetchInformationMedia(id);
    const body = await backendRes.arrayBuffer();
    return new NextResponse(body, {
      headers: {
        "Content-Type": backendRes.headers.get("content-type") ?? "application/octet-stream",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json(
      { error: "fetch_failed" },
      { status, headers: { "Cache-Control": "private, no-store" } },
    );
  }
}
