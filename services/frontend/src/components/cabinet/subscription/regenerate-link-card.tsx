"use client";

import { useState } from "react";
import { IconsaxCopy, IconsaxEye, IconsaxEyeSlash } from "@/components/ui/iconsax-link-icons";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { buttonVariants } from "@/components/ui/button-variants";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";

interface RegenerateLinkCardProps {
  initialUrl: string | null;
  t: Translations["subscription"];
}

function splitKey(url: string): { prefix: string; key: string } {
  try {
    const origin = new URL(url).origin;
    return { prefix: `${origin}/`, key: url.slice(origin.length + 1) };
  } catch {
    return { prefix: "", key: url };
  }
}

export function RegenerateLinkCard({ initialUrl, t }: RegenerateLinkCardProps) {
  const [url, setUrl] = useState(initialUrl);
  const [pending, setPending] = useState(false);
  const { copied, showCopied, resetCopied } = useCopyFeedback();
  const [revealed, setRevealed] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [warningOpen, setWarningOpen] = useState(false);
  const [status, setStatus] = useState<"idle" | "success" | "error">("idle");

  async function regenerate() {
    setConfirmOpen(false);
    setWarningOpen(false);
    setPending(true);
    setStatus("idle");
    try {
      const res = await fetch("/api/cabinet/subscription/regenerate", { method: "POST" });
      if (!res.ok) throw new Error("regenerate failed");
      const data: { subscription_url: string } = await res.json();
      setUrl(data.subscription_url);
      setRevealed(false);
      resetCopied();
      setStatus("success");
    } catch {
      setStatus("error");
    } finally {
      setPending(false);
    }
  }

  async function copyUrl() {
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      return;
    }
    showCopied();
  }

  return (
    <Card>
      <h2 className="text-base font-semibold mb-1">{t.regenerate_heading}</h2>
      <p className="text-sm text-muted-foreground mb-4">{t.regenerate_description}</p>

      {url && (
        <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center">
          <code className="w-full min-w-0 truncate rounded-md border border-border bg-background/60 px-3 py-2 text-xs sm:flex-1">
            <span>{splitKey(url).prefix}</span>
            <span
              className={`transition-[filter] motion-reduce:transition-none ${revealed ? "" : "blur-[5px] select-none"}`}
            >
              {splitKey(url).key}
            </span>
          </code>
          <div className="flex w-full items-center gap-2 sm:w-auto">
            <button
              type="button"
              onClick={() => setRevealed((r) => !r)}
              disabled={pending}
              aria-label={revealed ? t.regenerate_hide_button : t.regenerate_show_button}
              title={revealed ? t.regenerate_hide_button : t.regenerate_show_button}
              className={buttonVariants({ variant: "secondary", size: "xs", className: "h-9 w-9 shrink-0 p-0" })}
            >
              {revealed ? <IconsaxEyeSlash size={16} /> : <IconsaxEye size={16} />}
            </button>
            <button
              type="button"
              onClick={copyUrl}
              disabled={pending}
              className={buttonVariants({
                variant: "secondary",
                size: "xs",
                className: copied
                  ? "copy-outline min-w-0 flex-1 whitespace-nowrap border-transparent text-foreground sm:flex-initial"
                  : "min-w-0 flex-1 whitespace-nowrap sm:flex-initial",
              })}
            >
              {copied && <CopyOutline />}
              <IconsaxCopy size={16} />
              {copied ? t.regenerate_copied_label : t.regenerate_copy_button}
            </button>
          </div>
        </div>
      )}

      <div className="mt-2">
        <button
          type="button"
          onClick={() => setConfirmOpen(true)}
          disabled={pending}
          className={buttonVariants({
            variant: "secondary",
            size: "sm",
            className: "w-full whitespace-nowrap border-accent-bright text-accent-bright hover:bg-accent/10",
          })}
        >
          {t.regenerate_button}
        </button>
      </div>

      {status === "success" && <p className="mt-3 text-xs text-green-500">{t.regenerate_success}</p>}
      {status === "error" && <p className="mt-3 text-xs text-accent-bright">{t.regenerate_error}</p>}

      <ModalPresence>
        {confirmOpen && (
          <ConfirmModal
            heading={t.regenerate_confirm_heading}
            description={t.regenerate_confirm}
            confirmLabel={t.regenerate_button}
            cancelLabel={t.regenerate_cancel_button}
            onConfirm={() => {
              setConfirmOpen(false);
              setWarningOpen(true);
            }}
            onCancel={() => setConfirmOpen(false)}
          />
        )}
        {warningOpen && (
          <ConfirmModal
            heading={t.regenerate_warning_heading}
            description={t.regenerate_warning}
            confirmLabel={t.regenerate_button}
            cancelLabel={t.regenerate_cancel_button}
            onConfirm={regenerate}
            onCancel={() => setWarningOpen(false)}
          />
        )}
      </ModalPresence>
    </Card>
  );
}
