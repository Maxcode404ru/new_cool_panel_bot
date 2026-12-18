import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetPlan, CabinetTelegramCommunityOfferStatus, PublicPaymentMethod } from "@/lib/api";
import { PlanCheckoutCard } from "@/components/cabinet/subscription/plan-checkout-card";

interface PlanPickerProps {
  plans: CabinetPlan[];
  basePlans: CabinetPlan[];
  balance: string;
  paymentMethods: PublicPaymentMethod[];
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
  trafficResetDay: number;
  autoOpenPlanId?: number | null;
  initialPeriodId?: number | null;
  initialAddonQuantity?: number;
}

export function PlanPicker({
  plans,
  basePlans,
  balance,
  paymentMethods,
  t,
  lang,
  usdRubRate,
  communityOffer,
  telegramId,
  trafficResetDay,
  autoOpenPlanId = null,
  initialPeriodId,
  initialAddonQuantity,
}: PlanPickerProps) {
  return (
    <div className="space-y-6">
      <div className="text-center max-w-xl mx-auto">
        <h1 className="text-2xl font-bold tracking-tight mb-2">{t.picker_heading}</h1>
        <p className="text-sm text-muted-foreground">{t.picker_subtitle}</p>
      </div>

      {plans.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center">{t.plans_unavailable}</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {plans.map((plan) => (
            <PlanCheckoutCard
              key={plan.id}
              plan={plan}
              basePlan={basePlans.find((basePlan) => basePlan.id === plan.id) ?? null}
              balance={balance}
              paymentMethods={paymentMethods}
              t={t}
              lang={lang}
              usdRubRate={usdRubRate}
              communityOffer={communityOffer}
              telegramId={telegramId}
              trafficResetDay={trafficResetDay}
              autoOpen={autoOpenPlanId === plan.id}
              initialPeriodId={autoOpenPlanId === plan.id ? initialPeriodId : undefined}
              initialAddonQuantity={autoOpenPlanId === plan.id ? initialAddonQuantity : undefined}
            />
          ))}
        </div>
      )}
    </div>
  );
}
