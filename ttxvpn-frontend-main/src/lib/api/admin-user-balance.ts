import { backendFetch, BackendError } from "./client";

export type AdminBalanceFilter = "all" | "confirmed" | "cancelled" | "processing";
export type AdminBalanceAdjustmentMode = "add" | "deduct" | "set";

export interface AdminBalanceStatEntry {
  name: string;
  /** Canonical English method label supplied for top methods. */
  display_name?: string | null;
  count: number;
  total_amount: string;
}

export interface AdminUserBalanceStats {
  confirmed_topups: string;
  created_payments: number;
  top_providers: AdminBalanceStatEntry[];
  top_methods: AdminBalanceStatEntry[];
}

export interface AdminUserBalanceOperation {
  id: number;
  /** Row UUID; for payment rows (`payment_id` set) it addresses `/pay/{uuid}`. */
  uuid: string;
  payment_id: number | null;
  type: "payment" | "promo" | "admin_adjustment";
  adjustment_mode: AdminBalanceAdjustmentMode | null;
  description: string | null;
  amount: string;
  currency: string;
  status: string;
  provider: string | null;
  payment_method: string | null;
  /** Canonical English label supplied by the backend; do not derive it from the locale. */
  payment_method_display: string | null;
  created_at: string;
  completed_at: string | null;
  is_admin_action: boolean;
  admin_comment: string | null;
  provider_payment_url: string | null;
}

export interface AdminUserBalanceResponse {
  balance: string;
  stats: AdminUserBalanceStats;
  items: AdminUserBalanceOperation[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminUserBalanceAdjustment {
  mode: AdminBalanceAdjustmentMode;
  amount: string;
  comment: string | null;
}

export async function fetchAdminUserBalance(
  token: string,
  userId: number,
  params: { status: AdminBalanceFilter; page: number; pageSize: number },
): Promise<AdminUserBalanceResponse> {
  const query = new URLSearchParams({
    status: params.status,
    page: String(params.page),
    page_size: String(params.pageSize),
  });
  const res = await backendFetch(`/admin/users/${userId}/balance?${query}`, { method: "GET", token });
  if (!res.ok) throw new BackendError(res.status, "Failed to fetch user balance history");
  return res.json();
}

export async function adjustAdminUserBalance(
  token: string,
  userId: number,
  input: AdminUserBalanceAdjustment,
): Promise<{ balance: string }> {
  const res = await backendFetch(`/admin/users/${userId}/balance/adjust`, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) throw new BackendError(res.status, "Failed to adjust user balance");
  return res.json();
}
