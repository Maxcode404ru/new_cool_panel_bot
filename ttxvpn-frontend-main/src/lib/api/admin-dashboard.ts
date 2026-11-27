import { backendFetch, BackendError } from "./client";

export interface AdminUserStats {
  total: number;
  active: number;
  trial: number;
  inactive: number;
  banned: number;
}

// GET /admin/stats/users (AdminAuth)
export async function fetchAdminUserStats(token: string): Promise<AdminUserStats> {
  const res = await backendFetch("/admin/stats/users", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin user stats");
  }
  return res.json();
}

export interface AdminEarningsStats {
  today: string;
  week: string;
  month: string;
  all_time: string;
}

// GET /admin/stats/earnings (AdminAuth)
export async function fetchAdminEarningsStats(token: string): Promise<AdminEarningsStats> {
  const res = await backendFetch("/admin/stats/earnings", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin earnings stats");
  }
  return res.json();
}

export interface AdminSystemStats {
  cpu_percent: number;
  memory_used_bytes: number;
  memory_total_bytes: number;
  disk_used_bytes?: number | null;
  disk_free_bytes?: number | null;
  uptime_seconds: number;
}

// GET /admin/stats/system (AdminAuth)
export async function fetchAdminSystemStats(token: string): Promise<AdminSystemStats> {
  const res = await backendFetch("/admin/stats/system", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin system stats");
  }
  return res.json();
}

export interface AdminHealthStatus {
  backend: boolean;
  bot: boolean;
  database: boolean;
  remnawave: boolean;
}

// GET /admin/health (AdminAuth)
export async function fetchAdminHealth(token: string): Promise<AdminHealthStatus> {
  const res = await backendFetch("/admin/health", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin health status");
  }
  return res.json();
}
