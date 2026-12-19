import { handleExternalOAuthCallback } from "@/lib/external-oauth-callback";

export const dynamic = "force-dynamic";

export async function GET(request: Request, { params }: { params: Promise<{ provider: string }> }) {
  const { provider } = await params;
  return handleExternalOAuthCallback(request, provider);
}
