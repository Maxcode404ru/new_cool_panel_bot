"use client";

import { useEffect, useState } from "react";
import { RotateCw } from "lucide-react";
import { QrModal } from "@/components/cabinet/qr-modal";
import { CopyOutline } from "@/components/ui/copy-outline";
import { IconsaxCopy, IconsaxScanBarcode } from "@/components/ui/iconsax-link-icons";
import { buttonVariants } from "@/components/ui/button-variants";
import { ModalPresence } from "@/components/ui/modal-motion";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import type { TelegramLoginCodeFlow } from "@/hooks/use-telegram-login-code";
import { formatTelegramLoginCodeCountdown } from "@/lib/telegram-login-code";
import {
  buildTelegramLoginCommand,
  buildTelegramLoginDeepLink,
  normalizeTelegramBotUsername,
} from "@/lib/telegram-login";
import type { Translations } from "@/lib/i18n";

interface TelegramLoginCodePanelProps {
  flow: TelegramLoginCodeFlow;
  t: Translations["login"];
  username: string | null;
  unreachable: boolean;
}

function useRemainingSeconds(until: number): number {
  const [remaining, setRemaining] = useState(() => Math.max(0, Math.ceil((until - Date.now()) / 1000)));

  useEffect(() => {
    const tick = () => setRemaining(Math.max(0, Math.ceil((until - Date.now()) / 1000)));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [until]);

  return remaining;
}

function RateLimitCountdown({ until, template }: { until: number; template: string }) {
  const remaining = useRemainingSeconds(until);
  return <>{template.replace("{time}", formatTelegramLoginCodeCountdown(remaining))}</>;
}

function CodeExpiryCountdown({ until, prefix }: { until: number; prefix: string }) {
  const remaining = useRemainingSeconds(until);
  return (
    <>
      {prefix} {formatTelegramLoginCodeCountdown(remaining)}
    </>
  );
}

async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to the selection-based fallback.
  }

  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const copied = document.execCommand("copy");
    document.body.removeChild(textarea);
    return copied;
  } catch {
    return false;
  }
}

export function TelegramLoginCodePanel({
  flow,
  t,
  username,
  unreachable,
}: TelegramLoginCodePanelProps) {
  const { phase, code, expiresAt, retryAt } = flow;
  const { copied, showCopied } = useCopyFeedback();
  const [copyError, setCopyError] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const botUsername = normalizeTelegramBotUsername(username);
  const command = code ? buildTelegramLoginCommand(code) : "";
  const deepLink = code ? buildTelegramLoginDeepLink(code, botUsername) : null;

  useEffect(() => {
    setCopyError(false);
    setQrOpen(false);
  }, [code]);

  if (!botUsername) return null;

  async function handleCopy() {
    if (!command) return;
    const ok = await copyToClipboard(command);
    setCopyError(!ok);
    if (ok) showCopied();
  }

  const ready = phase === "ready" && command !== "" && deepLink !== null;

  return (
    <div className="w-full">
      <p className="text-sm leading-relaxed text-muted-foreground text-center">
        {unreachable ? t.code_login_unavailable_hint : t.code_login_description}
      </p>

      {(phase === "idle" || phase === "loading") && (
        <div className="mt-4 flex h-[74px] items-center justify-center gap-2 rounded-xl border border-border bg-background/40 text-sm text-muted-foreground" role="status">
          <RotateCw size={16} className="motion-safe:animate-spin" />
          {t.code_login_loading}
        </div>
      )}

      {ready && expiresAt !== null && (
        <div className="mt-4">
          <div className="mb-2 flex items-baseline justify-between gap-3 text-xs text-muted-foreground">
            <span>{t.code_login_command_label}</span>
            <span className="shrink-0 tabular-nums">
              <CodeExpiryCountdown until={expiresAt} prefix={t.code_login_expires_in_prefix} />
            </span>
          </div>

          <div className="flex items-center gap-2 rounded-md border border-border bg-background/60 py-1.5 pl-3 pr-1.5">
            <code
              aria-live="polite"
              className="min-w-0 flex-1 select-all truncate font-mono text-sm tracking-wide"
            >
              {command}
            </code>
            <button
              type="button"
              onClick={() => setQrOpen(true)}
              aria-label={t.code_login_qr_open}
              title={t.code_login_qr_open}
              className={buttonVariants({ variant: "secondary", size: "xs", className: "h-9 w-9 shrink-0 p-0" })}
            >
              <IconsaxScanBarcode size={16} />
            </button>
            <button
              type="button"
              onClick={() => void handleCopy()}
              aria-label={copied ? t.code_login_copied_label : t.code_login_copy_label}
              title={copied ? t.code_login_copied_label : t.code_login_copy_label}
              className={buttonVariants({
                variant: "secondary",
                size: "xs",
                className: copied
                  ? "copy-outline h-9 w-9 shrink-0 border-transparent p-0 text-foreground"
                  : "h-9 w-9 shrink-0 p-0",
              })}
            >
              {copied && <CopyOutline />}
              <IconsaxCopy size={16} />
            </button>
          </div>

          {copyError && (
            <p role="alert" className="mt-2 text-xs text-accent-bright">
              {t.code_login_copy_failed}
            </p>
          )}

          {retryAt !== null && (
            <p role="status" className="mt-2 text-center text-xs text-accent-bright">
              <RateLimitCountdown until={retryAt} template={t.code_login_poll_rate_limited} />
            </p>
          )}
        </div>
      )}

      {phase === "error" && (
        <p role="status" className="mt-4 text-center text-sm text-accent-bright">
          {t.code_login_error}
        </p>
      )}

      {phase === "rate_limited" && (
        <p role="status" className="mt-4 text-center text-sm text-accent-bright">
          {retryAt !== null
            ? <RateLimitCountdown until={retryAt} template={t.code_login_rate_limited} />
            : t.code_login_error}
        </p>
      )}

      {phase === "confirmed" && (
        <p role="status" className="mt-4 text-center text-sm text-muted-foreground">
          {t.code_login_signing_in}
        </p>
      )}

      <p className="mt-3 border-t border-border/60 pt-3 text-center text-xs text-muted-foreground">
        {t.code_login_bot_link}:{" "}
        <a
          href={`https://t.me/${botUsername}`}
          target="_blank"
          rel="noopener noreferrer"
          className="text-accent-bright hover:opacity-80"
        >
          @{botUsername}
        </a>
      </p>

      <ModalPresence>
        {qrOpen && deepLink && (
          <QrModal
            url={deepLink}
            heading={t.code_login_qr_heading}
            description={t.code_login_qr_hint}
            alt={t.code_login_qr_alt}
            copyLabel={t.code_login_qr_copy_label}
            copiedLabel={t.code_login_qr_copied_label}
            closeLabel={t.code_login_qr_close}
            onClose={() => setQrOpen(false)}
          />
        )}
      </ModalPresence>
    </div>
  );
}
