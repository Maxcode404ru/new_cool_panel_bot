import { fetchPublicBranding } from "@/lib/api/branding";
import { brandingFaviconSvg } from "@/lib/branding-mark";

export const dynamic = "force-dynamic";

export async function GET() {
  const branding = await fetchPublicBranding();
  return new Response(brandingFaviconSvg(branding.name, branding.accentBright), {
    status: 200,
    headers: {
      "Cache-Control": "no-store",
      "Content-Type": "image/svg+xml; charset=utf-8",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
