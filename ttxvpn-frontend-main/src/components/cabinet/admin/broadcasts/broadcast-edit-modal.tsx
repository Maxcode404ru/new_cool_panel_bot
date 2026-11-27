"use client";

import { useState, type ChangeEvent } from "react";
import { Modal } from "@/components/ui/modal";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { Switch } from "@/components/ui/switch";
import { buttonVariants } from "@/components/ui/button-variants";
import { useBroadcastMediaUpload } from "@/hooks/use-broadcast-media-upload";
import { informationMediaUrl } from "@/lib/information-media";
import {
  broadcastEditMode,
  buildBroadcastPatch,
  draftFromBroadcast,
  needsTargetRef,
  resolveBroadcastError,
  type BroadcastDraft,
} from "@/lib/broadcast-edit";
import type { Translations } from "@/lib/i18n";
import type { AdminBroadcast, AdminCampaign, AdminPrivilege } from "@/lib/api";
import { BroadcastTargetFields, broadcastInputClass } from "./broadcast-fields";

interface BroadcastEditModalProps {
  broadcast: AdminBroadcast;
  campaigns: AdminCampaign[] | null;
  privileges: AdminPrivilege[] | null;
  t: Translations["admin_broadcasts"];
  onSaved: (broadcast: AdminBroadcast) => void;
  onClose: () => void;
}

export function BroadcastEditModal({ broadcast, campaigns, privileges, t, onSaved, onClose }: BroadcastEditModalProps) {
  const mode = broadcastEditMode(broadcast);
  const [draft, setDraft] = useState<BroadcastDraft>(() => draftFromBroadcast(broadcast));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const media = useBroadcastMediaUpload(t.media_upload_error);

  const delivered = mode === "delivered";
  const patch = buildBroadcastPatch(broadcast, draft);
  const unchanged = Object.keys(patch).length === 0;
  const missingTargetRef = needsTargetRef(draft.target_category) && draft.target_ref_id === null;
  const showMediaField = !delivered || broadcast.media_asset_id !== null;
  const currentPreviewUrl =
    media.previewUrl ??
    (draft.media_asset_id !== null && draft.media_asset_id === broadcast.media_asset_id && broadcast.status === "sent"
      ? informationMediaUrl(broadcast.media_asset_id)
      : null);

  function update(changes: Partial<BroadcastDraft>) {
    setDraft((prev) => ({ ...prev, ...changes }));
  }

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const id = await media.upload(file);
    if (id !== null) update({ media_asset_id: id });
  }

  function removeMedia() {
    media.reset();
    update({ media_asset_id: null });
  }

  async function save() {
    if (unchanged) return;
    setSaving(true);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/broadcasts/${broadcast.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      const body: unknown = await res.json().catch(() => null);
      if (!res.ok) {
        setError(resolveBroadcastError(body, { ...t.errors, fallback: t.update_error }));
        return;
      }
      onSaved(body as AdminBroadcast);
    } catch {
      setError(t.update_error);
    } finally {
      setSaving(false);
    }
  }

  if (mode === null) return null;

  return (
    <Modal onClose={onClose} closeLabel={t.cancel_button} width="lg" dismissible={!saving}>
      <div className="space-y-4">
        <div className="pr-8">
          <h2 className="text-base font-semibold">{t.edit_heading.replace("{id}", String(broadcast.id))}</h2>
          {delivered && <p className="mt-2 text-sm text-muted-foreground leading-relaxed">{t.edit_delivered_hint}</p>}
        </div>

        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_body}</label>
          <textarea
            value={draft.body_markdown}
            onChange={(e) => update({ body_markdown: e.target.value })}
            rows={5}
            className={`resize-none ${broadcastInputClass()}`}
          />
          <p className="text-xs text-muted-foreground mt-1">{t.field_body_hint}</p>
          {draft.body_markdown.trim() && (
            <MarkdownContent limited className="mt-2 text-sm border border-border rounded-md p-3 bg-background/40">
              {draft.body_markdown}
            </MarkdownContent>
          )}
        </div>

        {showMediaField && (
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{delivered ? t.field_media_replace : t.field_media}</label>
            {draft.media_asset_id !== null && (
              <div className="flex items-center gap-3 mb-2">
                {currentPreviewUrl ? (
                  media.previewKind === "video" ? (
                    <video
                      src={currentPreviewUrl}
                      controls
                      muted
                      playsInline
                      className="h-20 w-20 rounded-md border border-border bg-muted object-cover"
                    />
                  ) : (
                    <img src={currentPreviewUrl} alt="" className="w-20 h-20 object-cover rounded-md border border-border" />
                  )
                ) : (
                  <span className="text-xs text-muted-foreground">{t.media_current}</span>
                )}
                {!delivered && (
                  <button
                    type="button"
                    onClick={removeMedia}
                    disabled={media.uploading}
                    className="text-xs text-muted-foreground hover:text-accent-bright transition-colors disabled:opacity-50"
                  >
                    {t.media_remove_button}
                  </button>
                )}
              </div>
            )}
            <input type="file" accept="image/*,video/*" onChange={handleFileChange} disabled={media.uploading || saving} className="text-sm" />
            {media.uploading && <p className="text-xs text-muted-foreground mt-1">{t.media_uploading}</p>}
            {media.error && <p className="text-xs text-accent-bright mt-1">{media.error}</p>}
          </div>
        )}

        {!delivered && (
          <>
            <BroadcastTargetFields
              category={draft.target_category}
              refId={draft.target_ref_id}
              campaigns={campaigns}
              privileges={privileges}
              t={t}
              onChange={(category, refId) => update({ target_category: category, target_ref_id: refId })}
            />

            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <div className="flex items-center justify-between gap-4">
                  <span className="text-sm text-muted-foreground">{t.field_silent}</span>
                  <Switch checked={draft.silent} onCheckedChange={(silent) => update({ silent })} ariaLabel={t.field_silent} />
                </div>
              </div>
              <div>
                <label className="text-sm text-muted-foreground block mb-1.5">{t.field_scheduled_at}</label>
                <input
                  type="datetime-local"
                  value={draft.scheduled_local}
                  onChange={(e) => update({ scheduled_local: e.target.value })}
                  className={broadcastInputClass()}
                />
                <p className="text-xs text-muted-foreground mt-1">{t.field_scheduled_at_edit_hint}</p>
              </div>
            </div>
          </>
        )}

        {error && <p className="text-sm text-accent-bright">{error}</p>}

        <div className="flex gap-2">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className={buttonVariants({ variant: "secondary", size: "md", className: "flex-1" })}
          >
            {t.cancel_button}
          </button>
          <button
            type="button"
            onClick={save}
            disabled={saving || unchanged || media.uploading || !draft.body_markdown.trim() || missingTargetRef}
            className={buttonVariants({ variant: "primary", size: "md", className: "flex-1" })}
          >
            {saving ? t.saving : t.save_button}
          </button>
        </div>
      </div>
    </Modal>
  );
}
