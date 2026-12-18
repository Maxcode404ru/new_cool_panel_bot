"use client";

import { Badge } from "@/components/ui/badge";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { formatDateTime } from "@/lib/format";
import { broadcastEditMode, isBroadcastRemoving } from "@/lib/broadcast-edit";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminBroadcast } from "@/lib/api";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

const STATUS_STYLE: Record<AdminBroadcast["status"], "default" | "accent" | "muted"> = {
  draft: "muted",
  scheduled: "default",
  sending: "default",
  sent: "muted",
  failed: "accent",
};

const ACTION_CLASS =
  "rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors disabled:opacity-50";

interface BroadcastListItemProps {
  broadcast: AdminBroadcast;
  lang: Locale;
  t: Translations["admin_broadcasts"];
  deleting: boolean;
  error: string | null;
  onEdit: () => void;
  onDelete: () => void;
}

export function BroadcastListItem({ broadcast: b, lang, t, deleting, error, onEdit, onDelete }: BroadcastListItemProps) {
  const removing = isBroadcastRemoving(b);
  const editable = broadcastEditMode(b) !== null;
  const pendingCount = b.telegram_pending_count ?? 0;

  return (
    <div className="bg-muted/90 border border-border rounded-lg p-4">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className={`min-w-0 flex-1 ${removing ? "opacity-60" : ""}`}>
          <div className="flex items-center gap-2 mb-1 flex-wrap">
            <span className="text-xs text-muted-foreground">#{b.id}</span>
            {removing ? (
              <Badge variant="accent">{t.removing_badge}</Badge>
            ) : (
              <Badge variant={STATUS_STYLE[b.status]}>{t[`status_${b.status}`]}</Badge>
            )}
            <span className="text-xs text-muted-foreground">{t[`target_${b.target_category}`]}</span>
          </div>
          <MarkdownContent limited className="text-sm line-clamp-2">{b.body_markdown}</MarkdownContent>
          <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            {b.scheduled_at && (
              <span>
                {t.scheduled_label}: {formatDateTime(b.scheduled_at, lang)}
              </span>
            )}
            {b.sent_at && (
              <span>
                {t.sent_label}: {formatDateTime(b.sent_at, lang)}
              </span>
            )}
            {b.edited_at && (
              <span>
                {t.edited_label}: {formatDateTime(b.edited_at, lang)}
              </span>
            )}
            {b.status !== "draft" && b.status !== "scheduled" && (
              <span>
                {t.stats_label}: {b.sent_count}/{b.total_recipients} · {t.stats_dnd}: {b.dnd_count} · {t.stats_blocked}: {b.blocked_count} · {t.stats_errors}: {b.error_count}
              </span>
            )}
          </div>
          {pendingCount > 0 && (
            <p className="mt-1.5 text-xs text-muted-foreground">
              {(removing ? t.telegram_removing : t.telegram_updating).replace("{count}", String(pendingCount))}
            </p>
          )}
        </div>

        {editable && (
          <Can permission="admin.content.manage">
            <div className="flex items-center gap-1 shrink-0">
              <button type="button" onClick={onEdit} disabled={deleting} className={`${ACTION_CLASS} hover:text-foreground`}>
                {t.edit_button}
              </button>
              <button type="button" onClick={onDelete} disabled={deleting} className={`${ACTION_CLASS} hover:text-accent-bright`}>
                {deleting ? t.deleting : t.delete_button}
              </button>
            </div>
          </Can>
        )}
      </div>
      {error && <p className="mt-2 text-xs text-accent-bright">{error}</p>}
    </div>
  );
}
