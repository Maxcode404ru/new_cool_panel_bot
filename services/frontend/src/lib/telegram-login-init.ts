import { NextResponse } from "next/server";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { cookies } from "next/headers";
import { telegramLoginInit, BackendError } from "@/lib/api";
import { CAMPAIGN_COOKIE_NAME, SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { normalizeCampaignLabel } from "@/lib/campaign-attribution";
import { createOAuthBinding, hasOAuthFlowCapacity } from "@/lib/oauth-browser-binding";
import { hasTermsConsent } from "@/lib/auth-consent";
import { sanitizeNextPath } from "@/lib/navigation";

/** Browser-facing Telegram init for GET /api/auth/telegram/login. */
export async function handleTelegramLoginInit(request: Request): Promise<NextResponse> {
  const url = new URL(request.url);
  const trustDevice = url.searchParams.get("trust_device") === "true";
  const mode = url.searchParams.get("mode") === "link" ? "link" : "login";
  const rawReturnPath = url.searchParams.get("return_path");
  const returnPath = rawReturnPath !== null ? sanitizeNextPath(rawReturnPath) : null;
  const forwardedReturnPath = returnPath && returnPath !== "/" && returnPath !== "/dashboard"
    ? returnPath
    : undefined;
  const storedReturnPath = mode === "login" ? forwardedReturnPath : undefined;

  if (mode === "login" && !hasTermsConsent(url.searchParams.get("terms_accepted"))) {
    return NextResponse.json({ error: "terms_required" }, { status: 400 });
  }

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
    const campaignLabel = mode === "login"
      ? normalizeCampaignLabel((await cookies()).get(CAMPAIGN_COOKIE_NAME)?.value) ?? undefined
      : undefined;
    const { authorization_url } = await telegramLoginInit(trustDevice, {
      mode,
      token,
      campaignLabel,
      ...(forwardedReturnPath ? { returnPath: forwardedReturnPath } : {}),
      ...(mode === "login" ? { termsAccepted: true } : {}),
    });
    const binding = createOAuthBinding(
      authorization_url,
      "telegram",
      mode,
      startedAt,
      Math.floor(Date.now() / 1000),
      storedReturnPath,
    );
    const response = NextResponse.json({ authorization_url });
    response.cookies.set(binding.name, binding.value, binding.options);
    return response;
  } catch (err) {
    const turnstileResponse = turnstileErrorResponse(err);
    if (turnstileResponse) return turnstileResponse;
    const status = err instanceof BackendError ? err.status : 502;
    return NextResponse.json({ error: "telegram_login_init_failed" }, { status });
  }
}
