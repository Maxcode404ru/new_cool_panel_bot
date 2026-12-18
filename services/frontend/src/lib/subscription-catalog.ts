import "server-only";
import type { Locale } from "@/lib/i18n";
import { fetchPlans, type CabinetPlan } from "@/lib/api/plans";
import { handleOptionalCabinetSectionError } from "@/lib/auth-guard";
import type { PersonalPlanCatalog } from "@/lib/subscription-renewal";

/**
 * Load the authenticated cabinet catalog without substituting the public one.
 * Authorization, Turnstile and maintenance redirects still propagate through
 * the shared guard; temporary catalog failures become a retryable UI state.
 */
export async function loadPersonalPlanCatalog(
  token: string,
  lang: Locale,
): Promise<PersonalPlanCatalog> {
  try {
    const plans: CabinetPlan[] = await fetchPlans(token, lang);
    return { status: "ready", plans };
  } catch (error) {
    await handleOptionalCabinetSectionError(error);
    return { status: "failed" };
  }
}
