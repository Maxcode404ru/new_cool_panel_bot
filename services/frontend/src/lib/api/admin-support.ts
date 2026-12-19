import { backendFetch, readErrorDetail, BackendError } from "./client";
import { BACKEND_UPLOAD_TIMEOUT_MS } from "./backend-request";
import { normalizeAdminSupportPendingCount } from "@/lib/support-ticket-status";

export interface AdminTicketMessage {
  id: number;
  sender_type: "user" | "admin";
  sender_admin_telegram_id: number | null;
  text: string | null;
  has_image: boolean;
  image_ids?: number[];
  created_at: string;
}

export interface AdminTicket {
  id: number;
  category: string;
  status: "open" | "closed";
  user_id: number | null;
  user_telegram_id: number | null;
  username: string | null;
  created_at: string;
  updated_at: string;
  closed_by: string | null;
  closed_at: string | null;
  remnawave_url: string | null;
  messages: AdminTicketMessage[];
}

export interface AdminTicketListResponse {
  items: AdminTicket[];
  total: number;
  page: number;
  page_size: number;
}

// GET /admin/support/categories (AdminAuth)
export async function fetchAdminSupportCategories(token: string): Promise<string[]> {
  const res = await backendFetch("/admin/support/categories", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin support categories");
  }
  return res.json();
}

// GET /admin/support/pending-count (AdminAuth) — open tickets awaiting an admin reply
export async function fetchAdminSupportPendingCount(token: string): Promise<number> {
  const res = await backendFetch("/admin/support/pending-count", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin support pending count");
  }
  return normalizeAdminSupportPendingCount(await res.json().catch(() => null));
}

// GET /admin/support/tickets (AdminAuth) — paginated, filterable by status/category
export async function fetchAdminSupportTickets(
  token: string,
  params: { status?: string; category?: string; page?: number; pageSize?: number }
): Promise<AdminTicketListResponse> {
  const search = new URLSearchParams();
  if (params.status) search.set("status", params.status);
  if (params.category) search.set("category", params.category);
  search.set("page", String(params.page ?? 1));
  search.set("page_size", String(params.pageSize ?? 20));
  const res = await backendFetch(`/admin/support/tickets?${search.toString()}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin support tickets");
  }
  return res.json();
}

// GET /admin/support/tickets/{id} (AdminAuth)
export async function fetchAdminSupportTicket(token: string, id: number): Promise<AdminTicket> {
  const res = await backendFetch(`/admin/support/tickets/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin support ticket");
  }
  return res.json();
}

// POST /admin/support/tickets/{id}/messages (AdminAuth, multipart: text?, image?)
export async function addAdminSupportTicketMessage(token: string, id: number, form: FormData): Promise<AdminTicket> {
  const res = await backendFetch(`/admin/support/tickets/${id}/messages`, {
    method: "POST",
    token,
    body: form,
    timeoutMs: BACKEND_UPLOAD_TIMEOUT_MS,
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to send admin support ticket message", detail);
  }
  return res.json();
}

// POST /admin/support/tickets/{id}/close (AdminAuth)
export async function closeAdminSupportTicket(token: string, id: number): Promise<AdminTicket> {
  const res = await backendFetch(`/admin/support/tickets/${id}/close`, { method: "POST", token });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to close admin support ticket", detail);
  }
  return res.json();
}

// GET /admin/support/tickets/{id}/messages/{messageId}/images/{imageId} (AdminAuth) — binary passthrough
export async function fetchAdminSupportTicketImage(token: string, id: number, messageId: number, imageId?: number): Promise<Response> {
  const imagePath = imageId === undefined ? "image" : `images/${imageId}`;
  const res = await backendFetch(`/admin/support/tickets/${id}/messages/${messageId}/${imagePath}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch ticket image");
  }
  return res;
}

// "all" is always present alongside one row per TICKET_CATEGORIES value.
export interface AdminSupportCategoryCount {
  category: string;
  today: number;
  week: number;
  month: number;
}

export interface AdminSupportResponseTime {
  category: string;
  // null when sample_count is 0 — no ticket in this category has a first
  // admin reply yet, so there's nothing to average.
  avg_response_seconds: number | null;
  sample_count: number;
}

export interface AdminSupportStats {
  open_count: number;
  created: AdminSupportCategoryCount[];
  response_time: AdminSupportResponseTime[];
}

// GET /admin/stats/statistics/support (AdminAuth)
export async function fetchAdminSupportStats(token: string): Promise<AdminSupportStats> {
  const res = await backendFetch("/admin/stats/statistics/support", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin support stats");
  }
  return res.json();
}
