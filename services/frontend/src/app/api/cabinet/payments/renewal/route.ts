import { NextResponse } from "next/server";
import { requireSession } from "@/lib/route-guard";
import { fetchMe, fetchPlans, fetchSubscription, fetchBalancePaymentMethods, fetchExchangeRate, BackendError } from "@/lib/api";
import { resolveRenewalSelection } from "@/lib/subscription-renewal";
import { turnstileErrorResponse } from "@/lib/turnstile-error-response";
import { getRequestLocale } from "@/lib/i18n-server";

export const dynamic = "force-dynamic";

/** Fresh post-payment balance and the same selection used by the subscription page. */
export async function GET() {
  const auth = await requireSession();
  if (auth instanceof NextResponse) return auth;
  try {
    const lang = await getRequestLocale();
    const [profile, subscription, plans, paymentMethods, exchangeRate] = await Promise.all([
      fetchMe(auth.token, lang), fetchSubscription(auth.token, lang), fetchPlans(auth.token, lang),
      fetchBalancePaymentMethods(auth.token), fetchExchangeRate(auth.token).catch(() => null),
    ]);
    const renewal = resolveRenewalSelection(subscription, plans);
    return NextResponse.json({
      ...renewal,
      plan: renewal.plan?.plan_type === "periodic" && renewal.plan.periods.length > 0 ? renewal.plan : null,
      balance: profile.balance, paymentMethods, usdRubRate: exchangeRate?.usd_rub_rate ?? null,
    }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const challenge = turnstileErrorResponse(error);
    if (challenge) return challenge;
    return NextResponse.json({ error: "renewal_unavailable" }, { status: error instanceof BackendError ? error.status : 502 });
  }
}
