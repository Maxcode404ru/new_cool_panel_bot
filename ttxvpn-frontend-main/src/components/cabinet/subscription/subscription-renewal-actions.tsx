"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { ModalPresence } from "@/components/ui/modal-motion";
import { PlanCheckoutModal } from "@/components/cabinet/subscription/plan-checkout-modal";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetPlan, CabinetTelegramCommunityOfferStatus, PublicPaymentMethod } from "@/lib/api";

interface SubscriptionRenewalActionsProps {
  plan: CabinetPlan | null;
  basePlan: CabinetPlan | null;
  periodId: number | null;
  carriedAddonQuantity: number;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
  balance: string;
  paymentMethods: PublicPaymentMethod[];
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
}

export function SubscriptionRenewalActions({
  plan,
  basePlan,
  periodId,
  carriedAddonQuantity,
  communityOffer,
  telegramId,
  balance,
  paymentMethods,
  t,
  lang,
  usdRubRate,
}: SubscriptionRenewalActionsProps) {
  const [renewalOpen, setRenewalOpen] = useState(false);

  return (
    <>
      <div className="flex w-full flex-col items-stretch justify-end gap-2 sm:w-auto sm:flex-row sm:items-center">
        <Link
          href="/subscription/manage"
          className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full whitespace-nowrap sm:w-auto" })}
        >
          {t.change_plan_button}
        </Link>
        {plan ? (
          <Button
            type="button"
            variant="primary"
            size="sm"
            className="w-full whitespace-nowrap sm:w-auto"
            onClick={() => setRenewalOpen(true)}
          >
            {t.renew_button}
          </Button>
        ) : (
          <Link
            href="/subscription/manage"
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full whitespace-nowrap sm:w-auto" })}
          >
            {t.renew_button}
          </Link>
        )}
      </div>

      <ModalPresence>
        {plan && renewalOpen && (
          <PlanCheckoutModal
            plan={plan}
            basePlan={basePlan}
            balance={balance}
            paymentMethods={paymentMethods}
            t={t}
            lang={lang}
            usdRubRate={usdRubRate}
            initialPeriodId={periodId}
            carriedAddonQuantity={carriedAddonQuantity}
            communityOffer={communityOffer}
            telegramId={telegramId}
            onClose={() => setRenewalOpen(false)}
          />
        )}
      </ModalPresence>
    </>
  );
}
