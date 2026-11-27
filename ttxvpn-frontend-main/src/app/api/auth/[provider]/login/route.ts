import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { cookies } from "next/headers";
import { externalLoginInit, BackendError, EXTERNAL_AUTH_PROVIDERS, type LinkableProvider } from "@/lib/api";
import { CAMPAIGN_COOKIE_NAME, SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { normalizeCampaignLabel } from "@/lib/campaign-attribution";
import { sanitizeReturnPath } from "@/lib/return-path";
import { createOAuthBinding, hasOAuthFlowCapacity } from "@/lib/oauth-browser-binding";

export const dynamic = "force-dynamic";

// Telegram keeps its own dedicated /api/auth/login (backend has a separate
// non-provider-neutral endpoint for it, see AGENT.md) — never routed here.
const LINKABLE_PROVIDERS = EXTERNAL_AUTH_PROVIDERS.filter((p) => p !== "telegram") as LinkableProvider[];

export async function GET(request: Request, { params }: { params: Promise<{ provider: string }> }) {
  const { provider } = await params;
  if (!LINKABLE_PROVIDERS.includes(provider as LinkableProvider)) {
    return NextResponse.json({ error: "unknown_provider" }, { status: 404 });
  }

  const url = new URL(request.url);
  const mode = url.searchParams.get("mode") === "link" ? "link" : "login";
  const returnPath = sanitizeReturnPath(url.searchParams.get("return_path"));

  let token: string | undefined;
  if (mode === "link") {
    const raw = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
    const session = raw ? await verifySession(raw) : null;
    if (!raw || !session) {
      return NextResponse.json({ error: "unauthorized" }, { status: 401 });
    }
    token = raw;
  }

  const cookieStore = await cookies();
  if (!hasOAuthFlowCapacity(cookieStore.getAll())) {
    return NextResponse.json({ error: "init_failed" }, { status: 409 });
  }
  const startedAt = Math.floor(Date.now() / 1000);

  try {
    const { authorization_url } = await externalLoginInit(provider, mode, {
      token,
      returnPath: returnPath !== "/" ? returnPath : undefined,
      campaignLabel: mode === "login"
        ? normalizeCampaignLabel((await cookies()).get(CAMPAIGN_COOKIE_NAME)?.value) ?? undefined
        : undefined,
    });
    const binding = createOAuthBinding(authorization_url, provider, mode, startedAt);
    const response = NextResponse.json({ authorization_url });
    response.cookies.set(binding.name, binding.value, binding.options);
    return response;
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    const detail = err instanceof BackendError && typeof err.detail === "string" ? err.detail : "init_failed";
    return NextResponse.json({ error: detail }, { status });
  }
}
