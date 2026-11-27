"use client";

import { useState } from "react";
import { IconsaxCopy, IconsaxScanBarcode } from "@/components/ui/iconsax-link-icons";
import { QrModal } from "@/components/cabinet/qr-modal";
import { ChangeCodeModal } from "@/components/cabinet/referrals/change-code-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";
import { useBranding } from "@/components/branding/branding-provider";

interface LinkCardProps {
  referralCode: string;
  codeKind: "auto" | "custom";
  t: Translations["referrals"];
}

const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME;
const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "https://vpn.twentur.com";

type LinkKind = "bot" | "web";

export function LinkCard({ referralCode, codeKind, t }: LinkCardProps) {
  const branding = useBranding();
  const { copied, showCopied } = useCopyFeedback<LinkKind>();
  const [qrOpenFor, setQrOpenFor] = useState<LinkKind | null>(null);
  const [changeCodeOpen, setChangeCodeOpen] = useState(false);

  const botLink = BOT_USERNAME ? `https://t.me/${BOT_USERNAME}?start=${referralCode}` : null;
  const webLink = `${SITE_URL}/r/${referralCode}`;
  const qrUrl = qrOpenFor === "bot" && botLink ? botLink : qrOpenFor === "web" ? webLink : null;

  async function copy(value: string, which: LinkKind) {
    await navigator.clipboard.writeText(value);
    showCopied(which);
  }

  return (
    <Card>
      <div className="flex items-center justify-between gap-3 mb-4">
        <h2 className="text-base font-semibold">{t.link_heading}</h2>
        <button
          type="button"
          onClick={() => setChangeCodeOpen(true)}
          className={buttonVariants({ variant: "secondary", size: "xs", className: "gap-1.5 shrink-0 text-xs" })}
        >
          {t.change_code_button}
        </button>
      </div>

      <div className="space-y-3">
        {botLink && (
          <div>
            <label className="text-xs text-muted-foreground block mb-1.5">{t.bot_link_label}</label>
            <div className="flex items-center gap-2">
              <code className="flex-1 min-w-0 truncate text-xs bg-background/60 border border-border rounded-md px-3 py-2">
                {botLink}
              </code>
              <button
                type="button"
                onClick={() => setQrOpenFor("bot")}
                aria-label={t.qr_open_button}
                className={buttonVariants({ variant: "secondary", size: "xs", className: "shrink-0 whitespace-nowrap" })}
              >
                <IconsaxScanBarcode size={16} />
                {t.qr_open_button}
              </button>
              <button
                type="button"
                onClick={() => copy(botLink, "bot")}
                className={buttonVariants({
                  variant: "secondary",
                  size: "xs",
                  className: copied === "bot" ? "copy-outline shrink-0 whitespace-nowrap border-transparent text-foreground" : "shrink-0 whitespace-nowrap",
                })}
              >
                {copied === "bot" && <CopyOutline />}
                <IconsaxCopy size={16} />
                {copied === "bot" ? t.qr_copied_label : t.qr_copy_button}
              </button>
            </div>
          </div>
        )}

        <div>
          <label className="text-xs text-muted-foreground block mb-1.5">{t.web_link_label}</label>
          <div className="flex items-center gap-2">
            <code className="flex-1 min-w-0 truncate text-xs bg-background/60 border border-border rounded-md px-3 py-2">
              {webLink}
            </code>
            <button
              type="button"
              onClick={() => setQrOpenFor("web")}
              aria-label={t.qr_open_button}
              className={buttonVariants({ variant: "secondary", size: "xs", className: "shrink-0 whitespace-nowrap" })}
            >
              <IconsaxScanBarcode size={16} />
              {t.qr_open_button}
            </button>
            <button
              type="button"
              onClick={() => copy(webLink, "web")}
              className={buttonVariants({
                variant: "secondary",
                size: "xs",
                className: copied === "web" ? "copy-outline shrink-0 whitespace-nowrap border-transparent text-foreground" : "shrink-0 whitespace-nowrap",
              })}
            >
              {copied === "web" && <CopyOutline />}
              <IconsaxCopy size={16} />
              {copied === "web" ? t.qr_copied_label : t.qr_copy_button}
            </button>
          </div>
        </div>
      </div>

      <ModalPresence>
        {qrUrl && (
          <QrModal
            url={qrUrl}
            heading={t.qr_modal_heading}
            alt={t.qr_alt}
            copyLabel={t.qr_copy_button}
            copiedLabel={t.qr_copied_label}
            closeLabel={t.qr_close_button}
            share={{
              label: t.qr_share_button,
              title: t.qr_share_title.replace("{brand}", branding.name),
              text: t.qr_share_text.replace("{brand}", branding.name),
            }}
            onClose={() => setQrOpenFor(null)}
          />
        )}
      </ModalPresence>

      <ModalPresence>
        {changeCodeOpen && (
          <ChangeCodeModal
            currentCode={referralCode}
            codeKind={codeKind}
            t={t}
            onClose={() => setChangeCodeOpen(false)}
          />
        )}
      </ModalPresence>
    </Card>
  );
}
