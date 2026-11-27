import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";
import { BACKEND_UPLOAD_TIMEOUT_MS } from "./backend-request";

export type BroadcastTargetCategory = "all" | "active" | "no_subscription" | "trial" | "expired" | "campaign" | "privilege";
export type BroadcastStatus = "draft" | "scheduled" | "sending" | "sent" | "failed";

export interface AdminBroadcast {
  id: number;
  body_markdown: string;
  media_asset_id: number | null;
  target_category: BroadcastTargetCategory;
  target_ref_id: number | null;
  silent: boolean;
  scheduled_at: string | null;
  status: BroadcastStatus;
  sent_at: string | null;
  total_recipients: number;
  sent_count: number;
  dnd_count: number;
  blocked_count: number;
  error_count: number;
  created_at: string;
  edited_at?: string | null;
  deleted_at?: string | null;
  telegram_pending_count?: number;
}

// POST /admin/broadcasts/media (AdminAuth, multipart/form-data)
export async function uploadBroadcastMedia(token: string, file: File): Promise<{ media_asset_id: number }> {
  const form = new FormData();
  form.append("file", file);
  const res = await backendFetch("/admin/broadcasts/media", {
    method: "POST",
    token,
    body: form,
    timeoutMs: BACKEND_UPLOAD_TIMEOUT_MS,
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to upload broadcast media", detail);
  }
  return res.json();
}

// POST /admin/broadcasts/preview-recipients (AdminAuth)
export async function previewBroadcastRecipients(
  token: string,
  targetCategory: BroadcastTargetCategory,
  targetRefId: number | null
): Promise<{ matched_count: number }> {
  const res = await backendFetch("/admin/broadcasts/preview-recipients", {
    method: "POST",
    token,
    body: JSON.stringify({ target_category: targetCategory, target_ref_id: targetRefId }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to preview broadcast recipients");
  }
  return res.json();
}

export interface AdminBroadcastInput {
  body_markdown: string;
  media_asset_id: number | null;
  target_category: BroadcastTargetCategory;
  target_ref_id: number | null;
  silent: boolean;
  // ISO datetime in UTC — convert from the admin's local UTC+3 input before calling.
  scheduled_at: string | null;
}

// POST /admin/broadcasts (AdminAuth)
export async function createAdminBroadcast(token: string, input: AdminBroadcastInput): Promise<AdminBroadcast> {
  const res = await backendFetch("/admin/broadcasts", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to create broadcast", detail);
  }
  return res.json();
}

// GET /admin/broadcasts (AdminAuth)
export async function fetchAdminBroadcasts(token: string): Promise<AdminBroadcast[]> {
  const res = await backendFetch("/admin/broadcasts", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin broadcasts");
  }
  return res.json();
}

// GET /admin/broadcasts/{id} (AdminAuth)
export async function fetchAdminBroadcast(token: string, id: number): Promise<AdminBroadcast> {
  const res = await backendFetch(`/admin/broadcasts/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin broadcast");
  }
  return res.json();
}

export type AdminBroadcastPatch = Partial<AdminBroadcastInput>;

// PATCH /admin/broadcasts/{id} (AdminAuth)
export async function updateAdminBroadcast(token: string, id: number, patch: AdminBroadcastPatch): Promise<AdminBroadcast> {
  const res = await backendFetch(`/admin/broadcasts/${id}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(patch),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to update broadcast", detail);
  }
  return res.json();
}

// DELETE /admin/broadcasts/{id} (AdminAuth)
export async function deleteAdminBroadcast(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/broadcasts/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to delete broadcast", detail);
  }
}
