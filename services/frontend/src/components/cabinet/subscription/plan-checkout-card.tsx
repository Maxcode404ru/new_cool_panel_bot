"use client";

import { useEffect, useState } from "react";
import { Gift } from "lucide-react";
import { formatBytes, formatCurrency } from "@/lib/format";
import { PlanCheckoutModal } from "@/components/cabinet/subscription/plan-checkout-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetPlan, CabinetTelegramCommunityOfferStatus, PublicPaymentMethod } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { PlanLocationsModal } from "@/components/cabinet/subscription/plan-locations-modal";
import { PlanDiscountBadge } from "@/components/cabinet/subscription/plan-discount-badge";
import { effectivePlanDiscountPercent } from "@/lib/plan-discount";
import { isGiftablePlan } from "@/lib/plan-visibility";

interface PlanCheckoutCardProps {
  plan: CabinetPlan;
  basePlan: CabinetPlan | null;
  balance: string;
  paymentMethods: PublicPaymentMethod[];
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
  trafficResetDay: number;
  autoOpen?: boolean;
  initialPeriodId?: number | null;
  initialAddonQuantity?: number;
  carriedAddonQuantity?: number;
}

export function PlanCheckoutCard({
  plan,
  basePlan,
  balance,
  paymentMethods,
  t,
  lang,
  usdRubRate,
  communityOffer,
  telegramId,
  trafficResetDay,
  autoOpen = false,
  initialPeriodId,
  initialAddonQuantity,
  carriedAddonQuantity = 0,
}: PlanCheckoutCardProps) {
  const purchasable = plan.plan_type === "periodic" && plan.periods.length > 0;
  const giftable = purchasable && isGiftablePlan(plan);
  const [modalOpen, setModalOpen] = useState(false);
  const [giftMode, setGiftMode] = useState(false);
  const [locationsOpen, setLocationsOpen] = useState(false);

  useEffect(() => {
    if (!autoOpen) return;
    setGiftMode(false);
    setModalOpen(true);

    const url = new URL(window.location.href);
    let changed = false;
    for (const key of ["renew", "plan_id", "period_id"]) {
      if (url.searchParams.has(key)) {
        url.searchParams.delete(key);
        changed = true;
      }
    }
    if (changed) {
      window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
    }
  }, [autoOpen]);

  const minPrice = purchasable
    ? Math.min(...plan.periods.map((p) => parseFloat(p.price)))
    : parseFloat(plan.price);
  const locationCategories = Array.isArray(plan.location_categories)
    ? plan.location_categories.filter((category) => category.locations.length > 0)
    : [];
  const locations = Array.isArray(plan.locations) ? plan.locations : null;
  const groups = Array.isArray(plan.location_groups) ? plan.location_groups.filter((group) => group.locations.length > 0) : null;
  const locationCount = groups ? groups.reduce((total, group) => total + group.locations.length, 0) : locations ? locations.length : locationCategories.reduce((total, category) => total + category.locations.length, 0);
  const trafficResetNotice = plan.traffic_limit_bytes === null
    ? null
    : plan.traffic_reset_mode === "global_monthly"
      ? t.traffic_reset_global_notice
      : plan.traffic_reset_mode === "billing_cycle_monthly"
        ? t.traffic_reset_billing_cycle_notice.replace("{day}", String(trafficResetDay))
        : null;

  return (
    <Card className="flex flex-col">
      <div className="mb-1 flex items-start justify-between gap-2">
        <h2 className="min-w-0 text-base font-semibold">
          <PlanName name={plan.display_name ?? plan.name} planId={plan.id} iconRevision={plan.icon_revision} />
        </h2>
        <PlanDiscountBadge percent={effectivePlanDiscountPercent(plan, null, communityOffer, telegramId)} label={t.period_discount} />
      </div>
      <div className="text-2xl font-bold text-accent-bright mb-4">
        {purchasable && plan.periods.length > 1 && (
          <span className="text-sm font-normal text-muted-foreground mr-1">{t.price_from_prefix}</span>
        )}
        {formatCurrency(minPrice, lang, usdRubRate)}
      </div>
      <div className={`space-y-1.5 text-sm text-muted-foreground ${trafficResetNotice ? "mb-3" : "mb-6"}`}>
        <div className="flex justify-between">
          <span>{t.plan_traffic}</span>
          <span className="text-foreground">
            {plan.traffic_limit_bytes === null ? t.plan_unlimited : formatBytes(plan.traffic_limit_bytes)}
          </span>
        </div>
        <div className="flex justify-between">
          <span>{t.plan_devices}</span>
          <span className="text-foreground">
            {plan.device_limit}
            {plan.device_limit_max !== null && plan.device_limit_max > plan.device_limit && (
              <span className="text-muted-foreground">
                {" "}({t.device_limit_max_suffix} {plan.device_limit_max})
              </span>
            )}
          </span>
        </div>
        {locationCount > 0 && (
          <div className="flex justify-between">
            <span>{t.plan_locations}</span>
            <button
              type="button"
              aria-haspopup="dialog"
              aria-expanded={locationsOpen}
              aria-label={t.plan_locations_open}
              onClick={() => setLocationsOpen(true)}
              className={buttonVariants({
                variant: "ghost",
                size: "xs",
                className: "h-auto px-0 py-0 text-foreground underline underline-offset-2 hover:text-accent-bright",
              })}
            >
              {locationCount}
            </button>
          </div>
        )}
      </div>
      {trafficResetNotice && (
        <div role="note" className="mb-6 rounded-lg border border-accent-mid/40 bg-accent/10 px-3 py-2 text-xs text-foreground">
          {trafficResetNotice}
        </div>
      )}

      {!purchasable ? (
        <p className="text-xs text-muted-foreground mt-auto">{t.not_purchasable_hint}</p>
      ) : (
        <div className="mt-auto flex items-stretch gap-2">
          <button
            type="button"
            onClick={() => {
              setGiftMode(false);
              setModalOpen(true);
            }}
            className={buttonVariants({ variant: "primary", size: "sm", className: "min-w-0 flex-1" })}
          >
            {t.plan_choose}
          </button>
          {giftable && (
            <button
              type="button"
              aria-label={t.gift_checkout_button}
              title={t.gift_checkout_button}
              onClick={() => {
                setGiftMode(true);
                setModalOpen(true);
              }}
              className={buttonVariants({ variant: "secondary", size: "sm", className: "shrink-0 px-3" })}
            >
              <Gift size={18} aria-hidden="true" />
            </button>
          )}
        </div>
      )}

      <ModalPresence>
        {locationsOpen && locationCount > 0 && (
          <PlanLocationsModal
            planId={plan.id}
            categories={locationCategories}
            locations={locations}
            groups={groups}
            t={t}
            onClose={() => setLocationsOpen(false)}
          />
        )}
        {modalOpen && (
          <PlanCheckoutModal
            plan={plan}
            basePlan={basePlan}
            balance={balance}
            paymentMethods={paymentMethods}
            t={t}
            lang={lang}
            usdRubRate={usdRubRate}
            initialPeriodId={initialPeriodId}
            initialAddonQuantity={initialAddonQuantity}
            carriedAddonQuantity={carriedAddonQuantity}
            communityOffer={communityOffer}
            telegramId={telegramId}
            initialGift={giftMode}
            onClose={() => setModalOpen(false)}
          />
        )}
      </ModalPresence>
    </Card>
  );
}
