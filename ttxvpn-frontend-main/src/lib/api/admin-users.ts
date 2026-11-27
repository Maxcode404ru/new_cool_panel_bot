import { backendFetch, BackendError } from "./client";

export interface AdminUserDbSummary {
  total: number;
  active: number;
  with_subscription: number;
  new_today: number;
  new_week: number;
  new_month: number;
  banned: number;
  bot_blocked: number;
}

// GET /admin/users/summary (AdminAuth)
export async function fetchAdminUserDbSummary(token: string): Promise<AdminUserDbSummary> {
  const res = await backendFetch("/admin/users/summary", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin user database summary");
  }
  return res.json();
}

export interface AdminUserListItem {
  id: number;
  telegram_id: number | null;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
  openid_display_name: string | null;
  openid_email: string | null;
  is_banned: boolean;
  bot_blocked: boolean;
  subscription_status: "active" | "inactive" | "expired";
}

export interface AdminUserListResponse {
  items: AdminUserListItem[];
  total: number;
  page: number;
  page_size: number;
}

// GET /admin/users (AdminAuth) — paginated, searchable by name/username/Telegram ID
export async function fetchAdminUsers(
  token: string,
  params: { query?: string; page?: number; pageSize?: number }
): Promise<AdminUserListResponse> {
  const search = new URLSearchParams();
  if (params.query) {
    search.set("query", params.query);
  }
  search.set("page", String(params.page ?? 1));
  search.set("page_size", String(params.pageSize ?? 30));
  const res = await backendFetch(`/admin/users?${search.toString()}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin users");
  }
  return res.json();
}
