"use client";

import { useEffect } from "react";
import type { Translations, Locale } from "@/lib/i18n";
import { PromoActivateForm } from "@/components/cabinet/balance/promo-activate-form";
import { Modal } from "@/components/ui/modal";

interface PromoActivateModalProps {
  t: Translations["promo_activate"];
  lang: Locale;
  onClose: () => void;
}

export function PromoActivateModal({ t, lang, onClose }: PromoActivateModalProps) {




  return (
    <Modal onClose={onClose} closeLabel={t.close_button}>
    <h2 className="text-base font-semibold mb-4">{t.card_heading}</h2>
    <PromoActivateForm t={t} lang={lang} />
    </Modal>
  );
}
