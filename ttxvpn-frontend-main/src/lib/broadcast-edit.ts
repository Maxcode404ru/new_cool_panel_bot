import type { AdminBroadcast, AdminBroadcastPatch, BroadcastTargetCategory } from "@/lib/api/admin-broadcasts";

// ── Admin local time (UTC+3) ──

const ADMIN_UTC_OFFSET_HOURS = 3;

export function utc3LocalToUtcIso(localValue: string): string {
  const [datePart, timePart] = localValue.split("T");
  const [y, m, d] = datePart.split("-").map(Number);
  const [hh, mm] = timePart.split(":").map(Number);
  return new Date(Date.UTC(y, m - 1, d, hh - ADMIN_UTC_OFFSET_HOURS, mm)).toISOString();
}

export function utcIsoToUtc3Local(iso: string): string {
  const shifted = new Date(new Date(iso).getTime() + ADMIN_UTC_OFFSET_HOURS * 3_600_000);
  return shifted.toISOString().slice(0, 16);
}

// ── Editability ──

export type BroadcastEditMode = "pending" | "delivered";

export function supportsBroadcastEditing(broadcast: AdminBroadcast): boolean {
  return typeof broadcast.telegram_pending_count === "number";
}

export function broadcastEditMode(broadcast: AdminBroadcast): BroadcastEditMode | null {
  if (!supportsBroadcastEditing(broadcast) || broadcast.deleted_at) return null;
  if (broadcast.status === "draft" || broadcast.status === "scheduled") return "pending";
  if (broadcast.status === "sent" || broadcast.status === "failed") return "delivered";
  return null;
}

export function isBroadcastRemoving(broadcast: AdminBroadcast): boolean {
  return Boolean(broadcast.deleted_at);
}

export function hasPendingTelegramWork(broadcasts: AdminBroadcast[]): boolean {
  return broadcasts.some((b) => Boolean(b.deleted_at) || (b.telegram_pending_count ?? 0) > 0);
}

// ── Edit draft ──

export interface BroadcastDraft {
  body_markdown: string;
  media_asset_id: number | null;
  target_category: BroadcastTargetCategory;
  target_ref_id: number | null;
  silent: boolean;
  scheduled_local: string;
}

export function draftFromBroadcast(broadcast: AdminBroadcast): BroadcastDraft {
  return {
    body_markdown: broadcast.body_markdown,
    media_asset_id: broadcast.media_asset_id,
    target_category: broadcast.target_category,
    target_ref_id: broadcast.target_ref_id,
    silent: broadcast.silent,
    scheduled_local: broadcast.scheduled_at ? utcIsoToUtc3Local(broadcast.scheduled_at) : "",
  };
}

export function needsTargetRef(category: BroadcastTargetCategory): boolean {
  return category === "campaign" || category === "privilege";
}

export function buildBroadcastPatch(broadcast: AdminBroadcast, draft: BroadcastDraft): AdminBroadcastPatch {
  const mode = broadcastEditMode(broadcast);
  const patch: AdminBroadcastPatch = {};
  if (mode === null) return patch;

  if (draft.body_markdown !== broadcast.body_markdown) patch.body_markdown = draft.body_markdown;

  if (draft.media_asset_id !== broadcast.media_asset_id) {
    if (mode === "pending" || (broadcast.media_asset_id !== null && draft.media_asset_id !== null)) {
      patch.media_asset_id = draft.media_asset_id;
    }
  }

  if (mode === "delivered") return patch;

  const targetRefId = needsTargetRef(draft.target_category) ? draft.target_ref_id : null;
  if (draft.target_category !== broadcast.target_category || targetRefId !== broadcast.target_ref_id) {
    patch.target_category = draft.target_category;
    patch.target_ref_id = targetRefId;
  }
  if (draft.silent !== broadcast.silent) patch.silent = draft.silent;

  const originalLocal = broadcast.scheduled_at ? utcIsoToUtc3Local(broadcast.scheduled_at) : "";
  if (draft.scheduled_local && draft.scheduled_local !== originalLocal) {
    patch.scheduled_at = utc3LocalToUtcIso(draft.scheduled_local);
  }
  return patch;
}

// ── Errors ──

const BROADCAST_ERROR_CODES = new Set([
  "broadcast_not_found",
  "broadcast_not_editable",
  "broadcast_field_locked",
  "broadcast_media_presence_locked",
  "broadcast_body_required",
  "broadcast_body_too_long",
  "broadcast_target_ref_required",
  "media_asset_not_found",
  "scheduled_at_timezone_required",
  "scheduled_at_in_past",
  "body_markdown_required",
  "target_category_required",
  "silent_required",
  "scheduled_at_required",
]);

export interface BroadcastErrorBody {
  error: string;
  max_length?: number;
}

export function broadcastErrorBody(detail: unknown, fallback: string): BroadcastErrorBody {
  if (typeof detail === "string" && BROADCAST_ERROR_CODES.has(detail)) return { error: detail };
  if (detail && typeof detail === "object") {
    const { code, max_length: maxLength } = detail as { code?: unknown; max_length?: unknown };
    if (code === "broadcast_body_too_long" && typeof maxLength === "number" && Number.isInteger(maxLength)) {
      return { error: code, max_length: maxLength };
    }
  }
  return { error: fallback };
}

export type BroadcastErrorMessages = Record<string, string> & {
  fallback: string;
  broadcast_body_too_long: string;
};

export function resolveBroadcastError(body: unknown, messages: BroadcastErrorMessages): string {
  if (!body || typeof body !== "object") return messages.fallback;
  const { error, max_length: maxLength } = body as { error?: unknown; max_length?: unknown };
  if (typeof error !== "string" || !BROADCAST_ERROR_CODES.has(error) || !messages[error]) return messages.fallback;
  if (error === "broadcast_body_too_long") {
    return messages.broadcast_body_too_long.replace("{max}", typeof maxLength === "number" ? String(maxLength) : "—");
  }
  return messages[error];
}
