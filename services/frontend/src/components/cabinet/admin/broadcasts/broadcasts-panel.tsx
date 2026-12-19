"use client";

import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { Clock, Eye, ImagePlus, Megaphone, Send, Users, VolumeX } from "lucide-react";
import { MarkdownContent } from "@/components/ui/markdown-content";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminBroadcast, AdminCampaign, AdminPrivilege, BroadcastTargetCategory } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { Switch } from "@/components/ui/switch";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { useBroadcastMediaUpload } from "@/hooks/use-broadcast-media-upload";
import {
  broadcastEditMode,
  hasPendingTelegramWork,
  needsTargetRef as categoryNeedsTargetRef,
  resolveBroadcastError,
  utc3LocalToUtcIso,
} from "@/lib/broadcast-edit";
import { BroadcastTargetFields, broadcastInputClass } from "./broadcast-fields";
import { BroadcastEditModal } from "./broadcast-edit-modal";
import { BroadcastListItem } from "./broadcast-list-item";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface BroadcastsPanelProps {
  broadcasts: AdminBroadcast[] | null;
  campaigns: AdminCampaign[] | null;
  privileges: AdminPrivilege[] | null;
  lang: Locale;
  t: Translations["admin_broadcasts"];
}

const TELEGRAM_SYNC_POLL_MS = 5_000;

export function BroadcastsPanel({ broadcasts, campaigns, privileges, lang, t }: BroadcastsPanelProps) {
  const [items, setItems] = useState(broadcasts ?? []);

  const [bodyMarkdown, setBodyMarkdown] = useState("");
  const [mediaAssetId, setMediaAssetId] = useState<number | null>(null);
  const media = useBroadcastMediaUpload(t.media_upload_error);

  const [targetCategory, setTargetCategory] = useState<BroadcastTargetCategory>("all");
  const [targetRefId, setTargetRefId] = useState<number | null>(null);
  const [silent, setSilent] = useState(false);
  const [scheduledLocal, setScheduledLocal] = useState("");
  const [scheduleMode, setScheduleMode] = useState<"now" | "scheduled">("now");

  const [previewCount, setPreviewCount] = useState<number | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const [editing, setEditing] = useState<AdminBroadcast | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState<AdminBroadcast | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});
  const [pollTick, setPollTick] = useState(0);

  const needsTargetRef = categoryNeedsTargetRef(targetCategory);
  const telegramSyncPending = hasPendingTelegramWork(items);

  useEffect(() => {
    if (!telegramSyncPending) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      const next = await fetch("/api/cabinet/admin/broadcasts", { cache: "no-store" })
        .then((res) => (res.ok ? (res.json() as Promise<AdminBroadcast[]>) : null))
        .catch(() => null);
      if (cancelled) return;
      if (next) setItems(next);
      setPollTick((tick) => tick + 1);
    }, TELEGRAM_SYNC_POLL_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [telegramSyncPending, pollTick]);

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const id = await media.upload(file);
    if (id !== null) setMediaAssetId(id);
  }

  function removeMedia() {
    setMediaAssetId(null);
    media.reset();
  }

  function setRowError(id: number, message: string | null) {
    setRowErrors((prev) => {
      const next = { ...prev };
      if (message === null) delete next[id];
      else next[id] = message;
      return next;
    });
  }

  function handleSaved(updated: AdminBroadcast) {
    setItems((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
    setRowError(updated.id, null);
    setEditing(null);
  }

  async function deleteBroadcast(target: AdminBroadcast) {
    setConfirmingDelete(null);
    setDeletingId(target.id);
    setRowError(target.id, null);
    try {
      const res = await fetch(`/api/cabinet/admin/broadcasts/${target.id}`, { method: "DELETE" });
      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        setRowError(target.id, resolveBroadcastError(body, { ...t.errors, fallback: t.delete_error }));
        return;
      }
      if (broadcastEditMode(target) === "pending") {
        setItems((prev) => prev.filter((item) => item.id !== target.id));
      } else {
        const deletedAt = new Date().toISOString();
        setItems((prev) => prev.map((item) => (item.id === target.id ? { ...item, deleted_at: deletedAt } : item)));
      }
    } catch {
      setRowError(target.id, t.delete_error);
    } finally {
      setDeletingId(null);
    }
  }

  async function preview() {
    setPreviewing(true);
    setPreviewError(null);
    try {
      const res = await fetch("/api/cabinet/admin/broadcasts/preview-recipients", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_category: targetCategory, target_ref_id: needsTargetRef ? targetRefId : null }),
      });
      if (!res.ok) throw new Error("preview failed");
      const result: { matched_count: number } = await res.json();
      setPreviewCount(result.matched_count);
    } catch {
      setPreviewError(t.action_error);
    } finally {
      setPreviewing(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bodyMarkdown.trim()) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const res = await fetch("/api/cabinet/admin/broadcasts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          body_markdown: bodyMarkdown,
          media_asset_id: mediaAssetId,
          target_category: targetCategory,
          target_ref_id: needsTargetRef ? targetRefId : null,
          silent,
          scheduled_at: scheduleMode === "scheduled" && scheduledLocal ? utc3LocalToUtcIso(scheduledLocal) : null,
        }),
      });
      if (!res.ok) {
        const body: unknown = await res.json().catch(() => null);
        setSubmitError(resolveBroadcastError(body, { ...t.errors, fallback: t.save_error }));
        return;
      }
      const created: AdminBroadcast = await res.json();
      setItems((prev) => [created, ...prev]);
      setBodyMarkdown("");
      setMediaAssetId(null);
      media.reset();
      setTargetCategory("all");
      setTargetRefId(null);
      setSilent(false);
      setScheduledLocal("");
      setScheduleMode("now");
      setPreviewCount(null);
    } catch {
      setSubmitError(t.save_error);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      <Can
        permission="admin.content.manage"
        fallback={<Card><p className="text-sm text-muted-foreground">{t.permission_denied}</p></Card>}
      >
      <form
        onSubmit={submit}
        className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,1fr)_360px]"
      >
        <Card padding="none" className="overflow-hidden">
          <div className="border-b border-border/60 p-5 sm:p-6">
            <div className="flex items-start gap-3">
              <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-lg border border-accent/30 bg-accent/10 text-accent-bright">
                <Megaphone size={18} />
              </span>
              <div>
                <h2 className="text-base font-semibold">{t.compose_heading}</h2>
                <p className="mt-1 text-sm text-muted-foreground">{t.compose_description}</p>
              </div>
            </div>
          </div>

          <div className="space-y-6 p-5 sm:p-6">
            <section className="space-y-3">
              <div className="flex flex-wrap items-end justify-between gap-2">
                <label htmlFor="broadcast-body" className="text-sm font-medium">{t.field_body}</label>
                <span className="text-xs text-muted-foreground">
                  {t.body_counter.replace("{count}", String(bodyMarkdown.length))}
                </span>
              </div>
              <textarea
                id="broadcast-body"
                value={bodyMarkdown}
                onChange={(e) => setBodyMarkdown(e.target.value)}
                rows={9}
                placeholder={t.field_body_placeholder}
                className={`min-h-[220px] resize-y ${broadcastInputClass()}`}
              />
              <p className="text-xs text-muted-foreground">{t.field_body_hint}</p>

              <div className="rounded-xl border border-border bg-background/40 p-4">
                <div className="mb-3 flex items-center gap-2 text-xs font-medium uppercase tracking-[0.14em] text-muted-foreground">
                  <Eye size={14} />
                  {t.preview_heading}
                </div>
                <div className="rounded-lg border border-border/70 bg-muted/40 p-4">
                  {bodyMarkdown.trim() ? (
                    <MarkdownContent limited className="text-sm">{bodyMarkdown}</MarkdownContent>
                  ) : (
                    <p className="text-sm text-muted-foreground">{t.preview_empty}</p>
                  )}
                  {media.previewUrl && (
                    <div className="mt-3 overflow-hidden rounded-md border border-border">
                      {media.previewKind === "video" ? (
                        <video
                          src={media.previewUrl}
                          controls
                          muted
                          playsInline
                          className="max-h-64 w-full bg-muted object-contain"
                        />
                      ) : (
                        <img src={media.previewUrl} alt="" className="max-h-64 w-full object-contain" />
                      )}
                    </div>
                  )}
                </div>
              </div>
            </section>

            <section className="space-y-3 border-t border-border/60 pt-6">
              <div className="flex items-start gap-2">
                <ImagePlus size={17} className="mt-0.5 shrink-0 text-accent-bright" />
                <div>
                  <div className="text-sm font-medium">{t.field_media}</div>
                  {!media.previewUrl && (
                    <p className="mt-0.5 text-xs text-muted-foreground">{t.media_choose_hint}</p>
                  )}
                </div>
              </div>

              {media.previewUrl ? (
                <div className="flex flex-col gap-3 rounded-xl border border-border bg-background/40 p-3 sm:flex-row sm:items-center">
                  <div className="h-20 w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-muted">
                    {media.previewKind === "video" ? (
                      <video src={media.previewUrl} muted playsInline className="h-full w-full object-cover" />
                    ) : (
                      <img src={media.previewUrl} alt="" className="h-full w-full object-cover" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-medium">{t.media_attached}</div>
                    <div className="text-xs text-muted-foreground">
                      {media.uploading ? t.media_uploading : t.media_ready}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-3">
                    {!media.uploading && (
                      <label
                        htmlFor="broadcast-media-replace"
                        className="cursor-pointer text-xs text-muted-foreground transition-colors hover:text-foreground"
                      >
                        {t.media_replace_button}
                        <input
                          id="broadcast-media-replace"
                          type="file"
                          accept="image/*,video/*"
                          onChange={handleFileChange}
                          disabled={media.uploading}
                          className="sr-only"
                        />
                      </label>
                    )}
                    <button
                      type="button"
                      onClick={removeMedia}
                      disabled={media.uploading}
                      className="text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
                    >
                      {t.media_remove_button}
                    </button>
                  </div>
                </div>
              ) : (
                <label
                  htmlFor="broadcast-media"
                  className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-border bg-background/30 px-4 py-6 text-center transition-colors hover:border-accent-mid hover:bg-muted/40"
                >
                  <ImagePlus size={20} className="text-accent-bright" />
                  <span className="text-sm font-medium">{t.media_choose}</span>
                  <span className="text-xs text-muted-foreground">{t.media_choose_hint}</span>
                  <input
                    id="broadcast-media"
                    type="file"
                    accept="image/*,video/*"
                    onChange={handleFileChange}
                    disabled={media.uploading}
                    className="sr-only"
                  />
                </label>
              )}
              {media.uploading && !media.previewUrl && <p className="text-xs text-muted-foreground">{t.media_uploading}</p>}
              {media.error && <p className="text-xs text-accent-bright">{media.error}</p>}
            </section>
          </div>
        </Card>

        <div className="space-y-4">
          <Card padding="sm" className="space-y-4">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Users size={17} className="text-accent-bright" />
              {t.audience_heading}
            </div>
            <BroadcastTargetFields
              category={targetCategory}
              refId={targetRefId}
              campaigns={campaigns}
              privileges={privileges}
              t={t}
              stacked
              onChange={(category, refId) => {
                setTargetCategory(category);
                setTargetRefId(refId);
                setPreviewCount(null);
              }}
            />
            <button
              type="button"
              onClick={preview}
              disabled={previewing || (needsTargetRef && targetRefId === null)}
              className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full" })}
            >
              {previewing ? t.previewing : t.preview_button}
            </button>
            {previewCount !== null && (
              <p className="rounded-lg border border-green-500/30 bg-green-500/10 px-3 py-2 text-sm text-green-500">
                {t.preview_result.replace("{count}", String(previewCount))}
              </p>
            )}
            {previewError && <p className="text-sm text-accent-bright">{previewError}</p>}
          </Card>

          <Card padding="sm" className="space-y-4">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Send size={17} className="text-accent-bright" />
              {t.delivery_heading}
            </div>

            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-sm">
                  <VolumeX size={15} className="text-muted-foreground" />
                  {t.field_silent}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{t.field_silent_hint}</p>
              </div>
              <Switch checked={silent} onCheckedChange={setSilent} ariaLabel={t.field_silent} />
            </div>

            <div className="space-y-2 border-t border-border/60 pt-4">
              <div className="flex items-center gap-1.5 text-sm">
                <Clock size={15} className="text-muted-foreground" />
                {t.delivery_time_label}
              </div>
              <div className="grid grid-cols-2 gap-1 rounded-lg border border-border bg-background/40 p-1">
                <button
                  type="button"
                  aria-pressed={scheduleMode === "now"}
                  onClick={() => {
                    setScheduleMode("now");
                    setScheduledLocal("");
                  }}
                  className={`rounded-md border px-3 py-1.5 text-xs transition-colors ${
                    scheduleMode === "now"
                      ? "border-border bg-muted text-foreground"
                      : "border-transparent text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {t.send_now}
                </button>
                <button
                  type="button"
                  aria-pressed={scheduleMode === "scheduled"}
                  onClick={() => setScheduleMode("scheduled")}
                  className={`rounded-md border px-3 py-1.5 text-xs transition-colors ${
                    scheduleMode === "scheduled"
                      ? "border-border bg-muted text-foreground"
                      : "border-transparent text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {t.schedule_mode}
                </button>
              </div>
              {scheduleMode === "scheduled" && (
                <div className="space-y-1.5 pt-1">
                  <input
                    type="datetime-local"
                    value={scheduledLocal}
                    onChange={(e) => setScheduledLocal(e.target.value)}
                    className={broadcastInputClass()}
                  />
                  <p className={`text-xs ${scheduledLocal ? "text-muted-foreground" : "text-accent-bright"}`}>
                    {scheduledLocal ? t.field_scheduled_at_hint : t.schedule_required_hint}
                  </p>
                </div>
              )}
            </div>

            <button
              type="submit"
              disabled={
                submitting ||
                !bodyMarkdown.trim() ||
                media.uploading ||
                (needsTargetRef && targetRefId === null) ||
                (scheduleMode === "scheduled" && !scheduledLocal)
              }
              className={buttonVariants({ variant: "primary", className: "w-full" })}
            >
              {submitting ? t.sending : scheduleMode === "scheduled" ? t.schedule_button : t.send_button}
            </button>
            {submitError && <p className="text-sm text-accent-bright">{submitError}</p>}
          </Card>
        </div>
      </form>
      </Can>

      <div>
        <h2 className="text-base font-semibold mb-3">{t.list_heading}</h2>
        {broadcasts === null ? (
          <p className="text-sm text-muted-foreground">{t.list_unavailable}</p>
        ) : items.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t.list_empty}</p>
        ) : (
          <div className="space-y-2">
            {items.map((b) => (
              <BroadcastListItem
                key={b.id}
                broadcast={b}
                lang={lang}
                t={t}
                deleting={deletingId === b.id}
                error={rowErrors[b.id] ?? null}
                onEdit={() => setEditing(b)}
                onDelete={() => setConfirmingDelete(b)}
              />
            ))}
          </div>
        )}
      </div>

      <ModalPresence>
        {editing && (
          <BroadcastEditModal
            key={editing.id}
            broadcast={editing}
            campaigns={campaigns}
            privileges={privileges}
            t={t}
            onSaved={handleSaved}
            onClose={() => setEditing(null)}
          />
        )}
      </ModalPresence>
      <ModalPresence>
        {confirmingDelete && (
          <ConfirmModal
            key={confirmingDelete.id}
            heading={t.delete_heading.replace("{id}", String(confirmingDelete.id))}
            description={broadcastEditMode(confirmingDelete) === "pending" ? t.delete_pending_hint : t.delete_delivered_hint}
            confirmLabel={t.delete_button}
            cancelLabel={t.cancel_button}
            onConfirm={() => void deleteBroadcast(confirmingDelete)}
            onCancel={() => setConfirmingDelete(null)}
          />
        )}
      </ModalPresence>
    </div>
  );
}
