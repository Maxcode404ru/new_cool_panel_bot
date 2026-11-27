"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import type { Translations, Locale } from "@/lib/i18n";
import { PromoActivateModal } from "@/components/cabinet/balance/promo-activate-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { ASSETS } from "@/lib/assets";

interface BalanceActionCardProps {
  label: string;
  value: string;
  t: Translations["dashboard"];
  promoT: Translations["promo_activate"];
  lang: Locale;
  maintenanceLocked: boolean;
}

export function BalanceActionCard({ label, value, t, promoT, lang, maintenanceLocked }: BalanceActionCardProps) {
  const router = useRouter();
  const [promoOpen, setPromoOpen] = useState(false);

  return (
    <Card>
      <div className="mb-4 flex items-center gap-2.5 text-sm text-foreground">
        <img src={ASSETS.navBalance} alt="" width={20} height={20} className="h-5 w-5 shrink-0 object-contain theme-adaptive-icon" />
        {label}
      </div>
      <div className="text-3xl font-bold text-accent-bright mb-4">{value}</div>
      <div className="flex flex-col sm:flex-row gap-2">
        <button
          type="button"
          onClick={() => setPromoOpen(true)}
          disabled={maintenanceLocked}
          className={buttonVariants({ variant: "secondary", size: "sm", className: "flex-1" })}
        >
          {t.balance_promo_button}
        </button>
        <button
          type="button"
          onClick={() => router.push("/balance")}
          disabled={maintenanceLocked}
          className={buttonVariants({ variant: "primary", size: "sm", className: "flex-1" })}
        >
          {t.balance_topup_button}
        </button>
      </div>

      <ModalPresence>
        {promoOpen && <PromoActivateModal t={promoT} lang={lang} onClose={() => setPromoOpen(false)} />}
      </ModalPresence>
    </Card>
  );
}
