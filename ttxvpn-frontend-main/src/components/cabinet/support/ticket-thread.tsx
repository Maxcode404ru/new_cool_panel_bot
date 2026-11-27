"use client";

import { useEffect, useRef, useState } from "react";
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
import type { Ticket } from "@/lib/api";
import { Card, cardVariants } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { TicketCategoryIcon } from "@/components/cabinet/support/ticket-category-icon";
import { SupportMessageImages } from "@/components/cabinet/support/support-message-images";

interface TicketThreadProps {
  initialTicket: Ticket;
  t: Translations["support"];
  lang: Locale;
  multiImageEnabled: boolean;
  onUpdate?: (ticket: Ticket) => void;
  remoteTicket?: Ticket;
  initialError?: string;
}

export function TicketThread({ initialTicket, t, lang, multiImageEnabled, onUpdate, remoteTicket, initialError }: TicketThreadProps) {
  const [ticket, setTicketState] = useState(initialTicket);
  const [text, setText] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const [sending, setSending] = useState(false);
  const [closing, setClosing] = useState(false);
  const [error, setError] = useState<string | null>(initialError ?? null);
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  function setTicket(next: Ticket) {
    setTicketState(next);
    onUpdate?.(next);
  }

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [ticket.messages.length]);

  useEffect(() => {
    if (!remoteTicket || remoteTicket.id !== ticket.id) return;
    if (
      remoteTicket.updated_at === ticket.updated_at &&
      remoteTicket.status === ticket.status &&
      remoteTicket.messages.length === ticket.messages.length
    ) {
      return;
    }
    setTicket(remoteTicket);
  }, [remoteTicket, ticket.id, ticket.messages.length, ticket.status, ticket.updated_at]);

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
      const res = await fetch(`/api/cabinet/support/tickets/${ticket.id}/messages`, { method: "POST", body: form });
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
      const res = await fetch(`/api/cabinet/support/tickets/${ticket.id}/close`, { method: "POST" });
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

  return (
    <div className="space-y-4">
      <Card padding="sm" className="flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold flex items-center gap-1.5">
            <TicketCategoryIcon category={ticket.category} size={15} className="text-muted-foreground shrink-0" />
            #{ticket.id} · {categoryLabel(t, ticket.category)}
          </div>
          <div className="text-xs text-muted-foreground">{formatDateTime(ticket.created_at, lang)}</div>
        </div>
        {ticket.status === "open" ? (
          <button
            type="button"
            onClick={handleClose}
            disabled={closing}
            className="text-xs text-muted-foreground hover:text-accent-bright transition-colors disabled:opacity-50"
          >
            {t.close_ticket_button}
          </button>
        ) : (
          <span className="text-xs text-muted-foreground">{t.closed_notice}</span>
        )}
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
              const isUser = message.sender_type === "user";
              return (
                <div key={message.id} className={`flex min-w-0 ${isUser ? "justify-end" : "justify-start"}`}>
                  <div
                    className={`min-w-0 max-w-[80%] rounded-xl px-3 py-2 ${
                      isUser ? "bg-gradient-accent text-white" : "bg-muted border border-border"
                    }`}
                  >
                    <div className="text-[11px] opacity-70 mb-0.5">
                      {isUser ? t.sender_you : t.sender_admin} · {formatDateTime(message.created_at, lang)}
                    </div>
                    {message.text && <p className="text-sm whitespace-pre-wrap break-words">{message.text}</p>}
                    <SupportMessageImages
                      basePath="/api/cabinet/support"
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
      )}
      {ticket.status !== "open" && error && <p className="text-xs text-accent-bright">{error}</p>}

      <ModalPresence>
        {lightboxSrc && <ImageLightbox src={lightboxSrc} closeLabel={t.image_close_label} onClose={() => setLightboxSrc(null)} />}
      </ModalPresence>
    </div>
  );
}
