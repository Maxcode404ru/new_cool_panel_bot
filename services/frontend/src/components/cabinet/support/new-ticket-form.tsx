"use client";

import { useState } from "react";
import {
  categoryLabel,
  categoryHint,
  sortCategories,
  extractImageFromClipboard,
  addTicketImages,
  createSupportMessageFormData,
  validateTicketImage,
  imageProblemMessage,
  mapTicketMessageError,
} from "@/lib/support";
import { ImageDropzone } from "@/components/ui/image-dropzone";
import { messageWithErrorNumber } from "@/lib/error-number";
import { TicketCategoryIcon, TicketInfoIcon } from "@/components/cabinet/support/ticket-category-icon";
import type { Translations } from "@/lib/i18n";
import type { Ticket } from "@/lib/api";
import { cardVariants } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { Presence, Reveal } from "@/components/ui/presence";
import { FADE_HIDDEN, FADE_VISIBLE, HINT_FADE_TRANSITION } from "@/lib/motion";

interface NewTicketFormProps {
  categories: string[];
  initialCategory?: string | null;
  t: Translations["support"];
  multiImageEnabled: boolean;
  onCancel: () => void;
  onCreated: (ticket: Ticket, warning?: string) => void;
}

export function NewTicketForm({ categories: categoriesProp, initialCategory, t, multiImageEnabled, onCancel, onCreated }: NewTicketFormProps) {
  const categories = sortCategories(categoriesProp);
  const preferredCategory = initialCategory && categories.includes(initialCategory) ? initialCategory : categories[0] ?? "";
  const [category, setCategory] = useState(preferredCategory);
  const [text, setText] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!category || !text.trim()) {
      setError(t.empty_message_error);
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch("/api/cabinet/support/tickets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category, text: text.trim() }),
      });
      const data = await res.json();
      if (!res.ok) {
        const message = data.detail === "too_many_open_tickets"
          ? t.too_many_open_tickets_error
          : data.detail === "message_too_long"
            ? t.message_too_long_error
            : t.create_error;
        setError(messageWithErrorNumber(message, data.error_number));
        return;
      }
      let ticket: Ticket = data;
      if (images.length > 0) {
        const form = createSupportMessageFormData("", images, multiImageEnabled);
        const imgRes = await fetch(`/api/cabinet/support/tickets/${ticket.id}/messages`, { method: "POST", body: form });
        if (imgRes.ok) {
          ticket = await imgRes.json();
        } else {
          const imgData = await imgRes.json().catch(() => null);
          onCreated(ticket, mapTicketMessageError(t, imgData?.detail));
          return;
        }
      }
      onCreated(ticket);
    } catch {
      setError(t.create_error);
    } finally {
      setSubmitting(false);
    }
  }

  const hint = categoryHint(t, category);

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

  return (
    <form onSubmit={handleSubmit} className={cardVariants({ className: "space-y-4" })}>
      <h2 className="text-base font-semibold">{t.create_heading}</h2>

      <div>
        <label className="text-xs text-muted-foreground block mb-1.5">{t.category_label}</label>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          {categories.map((c) => {
            const active = c === category;
            return (
              <button
                key={c}
                type="button"
                onClick={() => setCategory(c)}
                aria-pressed={active}
                className={`flex items-center gap-2 rounded-lg border px-3 py-2.5 text-sm text-left transition-colors ${
                  active ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
                }`}
              >
                <TicketCategoryIcon
                  category={c}
                  size={16}
                  className={`shrink-0 ${active ? "text-accent-bright" : "text-muted-foreground"}`}
                />
                <span className="flex-1">{categoryLabel(t, c)}</span>
              </button>
            );
          })}
        </div>
      </div>

      <Presence mode="wait">
        {hint && (
          <Reveal
            key={category}
            from={FADE_HIDDEN}
            to={FADE_VISIBLE}
            transition={HINT_FADE_TRANSITION}
            reducedMotion="opacity"
            className="flex items-start gap-2.5 rounded-lg border border-green-500/30 bg-green-500/10 px-3 py-2.5 text-xs"
          >
            <TicketInfoIcon size={15} className="text-green-500 shrink-0 mt-0.5" />
            <div>
              <p className="font-medium text-foreground mb-0.5">{t.category_hint_label}</p>
              <p className="text-muted-foreground">{hint}</p>
            </div>
          </Reveal>
        )}
      </Presence>

      <div>
        <label className="text-xs text-muted-foreground block mb-1.5">{t.message_label}</label>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onPaste={handlePaste}
          placeholder={t.message_placeholder}
          rows={4}
          maxLength={2000}
          className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid resize-none"
        />
      </div>

      {multiImageEnabled ? (
        <ImageDropzone
          multiple
          images={images}
          onImagesChange={setImages}
          onLimit={() => setError(t.too_many_images_error)}
          onError={(problem) => setError(imageProblemMessage(t, problem))}
          chooseLabel={t.attach_images_label}
          removeLabel={t.image_remove_button}
          dropLabel={t.drop_file_label}
          hintLabel={t.image_hint_multi}
        />
      ) : (
        <ImageDropzone
          image={images[0] ?? null}
          onChange={(image) => setImages(image ? [image] : [])}
          onError={(problem) => setError(imageProblemMessage(t, problem))}
          chooseLabel={t.choose_file_label}
          removeLabel={t.image_remove_button}
          dropLabel={t.drop_file_label}
          hintLabel={t.image_hint}
        />
      )}

      {error && <p className="text-xs text-accent-bright">{error}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={submitting}
          className={buttonVariants({ variant: "primary" })}
        >
          {t.submit_button}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t.cancel_button}
        </button>
      </div>
    </form>
  );
}
