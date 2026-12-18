"use client";

import { useState } from "react";
import { Gift } from "lucide-react";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetTelegramCommunityOfferStatus } from "@/lib/api";
import { CommunityOfferNotice } from "@/components/cabinet/balance/community-offer-notice";
import { PromoActivateModal } from "@/components/cabinet/balance/promo-activate-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface PromoActivateCardProps {
  t: Translations["promo_activate"];
  lang: Locale;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
}

export function PromoActivateCard({ t, lang, communityOffer, telegramId }: PromoActivateCardProps) {
  const [open, setOpen] = useState(false);

  return (
    <Card className="flex flex-col h-full">
      <h2 className="text-base font-semibold mb-4">{t.card_heading}</h2>

      <div className="flex items-center gap-2.5 mb-4 min-h-12 text-xs text-muted-foreground">
        <Gift size={16} className="shrink-0 text-accent-bright" />
        <p>{t.promo_intro}</p>
      </div>

      <button
        type="button"
        onClick={() => setOpen(true)}
        className={buttonVariants({ variant: "primary", className: "w-full" })}
      >
        {t.open_button}
      </button>

      <CommunityOfferNotice t={t} communityOffer={communityOffer} telegramId={telegramId} />

      <ModalPresence>
        {open && <PromoActivateModal t={t} lang={lang} onClose={() => setOpen(false)} />}
      </ModalPresence>
    </Card>
  );
}
