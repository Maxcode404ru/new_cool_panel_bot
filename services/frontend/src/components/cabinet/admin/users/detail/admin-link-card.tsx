"use client";

import { useState } from "react";
import { IconsaxCopy, IconsaxEye, IconsaxEyeSlash, IconsaxScanBarcode } from "@/components/ui/iconsax-link-icons";
import { QrModal } from "@/components/cabinet/qr-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";

interface AdminLinkCardProps {
  userId: number;
  initialUrl: string | null;
  t: Translations["admin_users"];
}

function splitKey(url: string): { prefix: string; key: string } {
  try {
    const origin = new URL(url).origin;
    return { prefix: `${origin}/`, key: url.slice(origin.length + 1) };
  } catch {
    return { prefix: "", key: url };
  }
}

export function AdminLinkCard({ userId, initialUrl, t }: AdminLinkCardProps) {
  const [url, setUrl] = useState(initialUrl);
  const [pending, setPending] = useState(false);
  const { copied, showCopied } = useCopyFeedback();
  const [revealed, setRevealed] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [status, setStatus] = useState<"idle" | "success" | "error">("idle");

  async function regenerate() {
    if (!window.confirm(t.detail_regen_link_confirm)) return;
    setPending(true);
    setStatus("idle");
    try {
      const res = await fetch(`/api/cabinet/admin/users/${userId}/subscription/regenerate-link`, { method: "POST" });
      if (!res.ok) throw new Error("regenerate failed");
      const data: { subscription_url: string } = await res.json();
      setUrl(data.subscription_url);
      setRevealed(false);
      setStatus("success");
    } catch {
      setStatus("error");
    } finally {
      setPending(false);
    }
  }

  async function copyUrl() {
    if (!url) return;
    await navigator.clipboard.writeText(url);
    showCopied();
  }

  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.detail_link_heading}</h2>

      {url ? (
        <div className="flex items-center gap-2 mb-4">
          <code className="flex-1 min-w-0 truncate text-xs bg-background/60 border border-border rounded-md px-3 py-2">
            <span>{splitKey(url).prefix}</span>
            <span className={`transition-[filter] motion-reduce:transition-none ${revealed ? "" : "blur-[5px] select-none"}`}>{splitKey(url).key}</span>
          </code>
          <button
            type="button"
            onClick={() => setRevealed((r) => !r)}
            aria-label={revealed ? t.detail_hide_link_button : t.detail_show_link_button}
            title={revealed ? t.detail_hide_link_button : t.detail_show_link_button}
            className={buttonVariants({ variant: "secondary", size: "xs", className: "h-9 w-9 shrink-0 p-0" })}
          >
            {revealed ? <IconsaxEyeSlash size={16} /> : <IconsaxEye size={16} />}
          </button>
          <button
            type="button"
            onClick={copyUrl}
            className={buttonVariants({
              variant: "secondary",
              size: "xs",
              className: copied ? "copy-outline shrink-0 whitespace-nowrap border-transparent text-foreground" : "shrink-0 whitespace-nowrap",
            })}
          >
            {copied && <CopyOutline />}
            <IconsaxCopy size={16} />
            {copied ? t.detail_qr_copied_label : t.detail_qr_copy_button}
          </button>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground mb-4">{t.detail_subscription_none}</p>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Can permission="admin.database.manage">
          <button
            type="button"
            onClick={regenerate}
            disabled={pending}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "border-accent-bright text-accent-bright hover:border-accent-bright hover:bg-accent/10" })}
          >
            {t.detail_regen_link_button}
          </button>
        </Can>
        {url && (
          <button
            type="button"
            onClick={() => setQrOpen(true)}
            className={buttonVariants({ variant: "secondary", size: "sm" })}
          >
            <IconsaxScanBarcode size={16} />
            {t.detail_qr_open_button}
          </button>
        )}
      </div>

      {status === "success" && <p className="mt-3 text-xs text-green-500">{t.detail_regen_link_success}</p>}
      {status === "error" && <p className="mt-3 text-xs text-accent-bright">{t.detail_action_error}</p>}

      <ModalPresence>
        {qrOpen && url && (
          <QrModal
            url={url}
            heading={t.detail_qr_modal_heading}
            alt={t.detail_qr_alt}
            copyLabel={t.detail_qr_copy_button}
            copiedLabel={t.detail_qr_copied_label}
            closeLabel={t.detail_qr_close_button}
            onClose={() => setQrOpen(false)}
          />
        )}
      </ModalPresence>
    </Card>
  );
}
