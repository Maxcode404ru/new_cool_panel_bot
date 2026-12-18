import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { fetchAdminSupportTicketImage, BackendError } from "@/lib/api";
import { requireAdminSession } from "@/lib/route-guard";

export const dynamic = "force-dynamic";

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string; messageId: string; imageId: string }> },
) {
  const auth = await requireAdminSession();
  if (auth instanceof NextResponse) return auth;
  const { token } = auth;

  const { id: idParam, messageId: messageIdParam, imageId: imageIdParam } = await params;
  const id = Number(idParam);
  const messageId = Number(messageIdParam);
  const imageId = Number(imageIdParam);
  if (![id, messageId, imageId].every((value) => Number.isInteger(value) && value > 0)) {
    return NextResponse.json({ error: "invalid_id" }, { status: 400 });
  }

  try {
    const backendRes = await fetchAdminSupportTicketImage(token, id, messageId, imageId);
    const body = await backendRes.arrayBuffer();
    return new NextResponse(body, {
      headers: {
        "Content-Type": backendRes.headers.get("content-type") ?? "application/octet-stream",
        "Cache-Control": "private, max-age=3600",
      },
    });
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "fetch_failed" }, { status });
  }
}
