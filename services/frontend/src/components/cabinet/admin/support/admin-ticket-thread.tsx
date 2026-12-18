"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  categoryLabel,
  extractImageFromClipboard,
  addTicketImages,
  createSupportMessageFormData,
  validateTicketImage,
  imageProblemMessage,
  mapTicketMessageError,
  CHAT_BACKGROUND_PATTERN,
} from "@/lib/support";
import { formatDateTime } from "@/lib/format";
import { ImageDropzone } from "@/components/ui/image-dropzone";
import { ImageLightbox } from "@/components/ui/image-lightbox";
import { ModalPresence } from "@/components/ui/modal-motion";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminTicket } from "@/lib/api";
import { Card, cardVariants } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { TicketCategoryIcon } from "@/components/cabinet/support/ticket-category-icon";
import { SupportMessageImages } from "@/components/cabinet/support/support-message-images";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { ticketClosureLabelKey } from "@/lib/support-ticket-status";

interface AdminTicketThreadProps {
  initialTicket: AdminTicket;
  t: Translations["admin_support"];
  lang: Locale;
  multiImageEnabled: boolean;
  onUpdate?: (ticket: AdminTicket) => void;
  remoteTicket?: AdminTicket;
}

export function AdminTicketThread({ initialTicket, t, lang, multiImageEnabled, onUpdate, remoteTicket }: AdminTicketThreadProps) {
  const [ticket, setTicketState] = useState(initialTicket);
  const [text, setText] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const [sending, setSending] = useState(false);
  const [closing, setClosing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  function setTicket(next: AdminTicket) {
    setTicketState(next);
    onUpdate?.(next);
  }

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [ticket.messages.length]);

  useEffect(() => {
    if (remoteTicket && remoteTicket.messages.length > ticket.messages.length) {
      setTicket(remoteTicket);
    }
  }, [remoteTicket]);

  function handlePaste(e: React.ClipboardEvent<HTMLTextAreaElement>) {
    const file = extractImageFromClipboard(e.clipboardData);
    if (file) {
      e.preventDefault();
      const problem = validateTicketImage(file);
      if (multiImageEnabled) {
        const result = addTicketImages(images, [file]);
        setImages(result.images);
        if (result.problem === "limit") setError(t.too_many_images_error);
        else if (result.problem) setError(imageProblemMessage(t, result.problem));
      } else if (problem) {
        setError(imageProblemMessage(t, problem));
      } else {
        setImages([file]);
      }
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim() && images.length === 0) {
      setError(t.empty_message_error);
      return;
    }
    setSending(true);
    setError(null);
    const form = createSupportMessageFormData(text, images, multiImageEnabled);
    try {
      const res = await fetch(`/api/cabinet/admin/support/tickets/${ticket.id}/messages`, { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) {
        setError(mapTicketMessageError(t, data.detail));
        return;
      }
      setTicket(data);
      setText("");
      setImages([]);
    } catch {
      setError(t.send_error);
    } finally {
      setSending(false);
    }
  }

  async function handleClose() {
    if (!window.confirm(t.close_ticket_confirm)) return;
    setClosing(true);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/support/tickets/${ticket.id}/close`, { method: "POST" });
      if (!res.ok) {
        setError(t.close_error);
        return;
      }
      setTicket(await res.json());
    } catch {
      setError(t.close_error);
    } finally {
      setClosing(false);
    }
  }

  const closureLabelKey = ticketClosureLabelKey(ticket.closed_by);

  return (
    <div className="space-y-4">
      <Card padding="sm" className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <div className="text-sm font-semibold flex items-center gap-1.5">
            <TicketCategoryIcon category={ticket.category} size={15} className="text-muted-foreground shrink-0" />
            #{ticket.id} · {categoryLabel(t, ticket.category)}
          </div>
          <div className="text-xs text-muted-foreground">
            {t.row_user_label}: {ticket.username ? `@${ticket.username}` : (ticket.user_telegram_id ?? t.row_user_unknown)}
          </div>
          <div className="mt-1 text-[11px] text-muted-foreground">
            {t.opened_at_label}: {formatDateTime(ticket.created_at, lang)}
            {ticket.closed_at && <> · {t.closed_at_label}: {formatDateTime(ticket.closed_at, lang)}</>}
          </div>
        </div>
        <div className="flex items-center flex-wrap justify-end gap-2">
          {ticket.user_id !== null && (
            <Link
              href={`/admin/database/users/${ticket.user_id}`}
              target="_blank"
              rel="noreferrer"
              className={buttonVariants({ variant: "secondary", size: "xs" })}
            >
              {t.open_profile_button}
            </Link>
          )}
          {ticket.remnawave_url && (
            <a
              href={ticket.remnawave_url}
              target="_blank"
              rel="noreferrer"
              className={buttonVariants({ variant: "secondary", size: "xs" })}
            >
              {t.open_subscription_button}
            </a>
          )}
          {ticket.status === "open" ? (
            <Can permission="admin.support.close">
              <button
                type="button"
                onClick={handleClose}
                disabled={closing}
                className="text-xs text-muted-foreground hover:text-accent-bright transition-colors disabled:opacity-50"
              >
                {t.close_ticket_button}
              </button>
            </Can>
          ) : (
            <span className="text-xs text-muted-foreground">
              {t.closed_notice}
              {closureLabelKey && <> ({t[closureLabelKey]})</>}
            </span>
          )}
        </div>
      </Card>

      <div
        ref={scrollRef}
        className="relative overflow-x-hidden overflow-y-auto max-h-[60vh] bg-muted/90 backdrop-blur-sm border border-border rounded-xl p-4"
      >
        {/* Wrapped in its own relative box (not the scroll viewport) so the
            background sizes to the full message list, not the clipped
            viewport — it scrolls together with the messages and tiles
            instead of stretching across an ever-growing thread. */}
        <div className="relative">
          <div
            aria-hidden="true"
            style={{ backgroundImage: `url('${CHAT_BACKGROUND_PATTERN}')`, backgroundRepeat: "repeat", backgroundSize: "375px 812px" }}
            className="absolute inset-0 opacity-[0.06] pointer-events-none"
          />
          <div className="relative space-y-3">
            {ticket.messages.map((message) => {
              const isAdmin = message.sender_type === "admin";
              return (
                <div key={message.id} className={`flex min-w-0 ${isAdmin ? "justify-end" : "justify-start"}`}>
                  <div
                    className={`min-w-0 max-w-[80%] rounded-xl px-3 py-2 ${
                      isAdmin ? "bg-gradient-accent text-white" : "bg-muted border border-border"
                    }`}
                  >
                    <div className="text-[11px] opacity-70 mb-0.5">
                      {isAdmin ? t.sender_admin : t.sender_user} · {formatDateTime(message.created_at, lang)}
                    </div>
                    {message.text && <p className="text-sm whitespace-pre-wrap break-words">{message.text}</p>}
                    <SupportMessageImages
                      basePath="/api/cabinet/admin/support"
                      ticketId={ticket.id}
                      messageId={message.id}
                      imageIds={message.image_ids}
                      hasImage={message.has_image}
                      onOpen={setLightboxSrc}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {ticket.status === "open" && (
        <Can permission="admin.support.reply">
          <form onSubmit={handleSend} className={cardVariants({ padding: "sm", className: "space-y-2" })}>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onPaste={handlePaste}
            placeholder={t.reply_placeholder}
            rows={3}
            maxLength={2000}
            className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid resize-none"
          />
          <div className="flex items-center justify-between gap-2">
            <ImageDropzone
              {...(multiImageEnabled
                ? {
                    multiple: true as const,
                    images,
                    onImagesChange: setImages,
                    onLimit: () => setError(t.too_many_images_error),
                    chooseLabel: t.attach_images_label,
                    hintLabel: t.image_hint_multi,
                  }
                : {
                    image: images[0] ?? null,
                    onChange: (image: File | null) => setImages(image ? [image] : []),
                    chooseLabel: t.attach_image_label,
                    hintLabel: t.image_hint,
                  })}
              onError={(problem) => setError(imageProblemMessage(t, problem))}
              variant="compact"
              removeLabel={t.image_remove_button}
              dropLabel=""
            />
            <span className="text-[11px] text-muted-foreground shrink-0">{multiImageEnabled ? t.image_hint_multi : t.image_hint}</span>
          </div>
          {error && <p className="text-xs text-accent-bright">{error}</p>}
          <button
            type="submit"
            disabled={sending}
            className={buttonVariants({ variant: "primary", className: "w-full" })}
          >
            {t.send_button}
          </button>
        </form>
        </Can>
      )}
      {ticket.status !== "open" && error && <p className="text-xs text-accent-bright">{error}</p>}

      <ModalPresence>
        {lightboxSrc && <ImageLightbox src={lightboxSrc} closeLabel={t.image_close_label} onClose={() => setLightboxSrc(null)} />}
      </ModalPresence>
    </div>
  );
}
