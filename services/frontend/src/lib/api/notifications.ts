import { backendFetch, BackendError } from "./client";

export interface CabinetNotification {
  id: number;
  type: string;
  ticket_id: number | null;
  privilege_id: number | null;
  broadcast_id: number | null;
  message?: string | null;
  read: boolean;
  created_at: string;
}

export interface CabinetNotificationsResponse {
  items: CabinetNotification[];
  unread_count: number;
}

// GET /me/notifications (CabinetAuth)
export async function fetchNotifications(token: string): Promise<CabinetNotificationsResponse> {
  const res = await backendFetch("/me/notifications", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch notifications");
  }
  return res.json();
}

// POST /me/notifications/read-all (CabinetAuth) — ticketId scopes the mark-read
// to one ticket's notifications instead of all of the caller's notifications.
export async function markNotificationsRead(token: string, ticketId?: number): Promise<{ unread_count: number }> {
  const search = ticketId !== undefined ? `?ticket_id=${ticketId}` : "";
  const res = await backendFetch(`/me/notifications/read-all${search}`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to mark notifications as read");
  }
  return res.json();
}

// DELETE /me/notifications (CabinetAuth)
export async function clearNotifications(token: string): Promise<{ unread_count: number }> {
  const res = await backendFetch("/me/notifications", { method: "DELETE", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to clear notifications");
  }
  return res.json();
}
