import { backendFetch, readErrorDetail, BackendError } from "./client";
import { BACKEND_UPLOAD_TIMEOUT_MS } from "./backend-request";

export type TicketStatus = "open" | "closed";
export type TicketSenderType = "user" | "admin";

export interface TicketMessage {
  id: number;
  sender_type: TicketSenderType;
  text: string | null;
  has_image: boolean;
  image_ids?: number[];
  created_at: string;
}

export interface Ticket {
  id: number;
  category: string;
  status: TicketStatus;
  created_at: string;
  updated_at: string;
  messages: TicketMessage[];
}

// GET /me/support/categories (CabinetAuth)
export async function fetchSupportCategories(token: string): Promise<string[]> {
  const res = await backendFetch("/me/support/categories", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch support categories");
  }
  return res.json();
}

// GET /me/support/tickets (CabinetAuth)
export async function fetchSupportTickets(token: string): Promise<Ticket[]> {
  const res = await backendFetch("/me/support/tickets", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch support tickets");
  }
  return res.json();
}

// POST /me/support/tickets (CabinetAuth)
export async function createSupportTicket(token: string, input: { category: string; text: string }): Promise<Ticket> {
  const res = await backendFetch("/me/support/tickets", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create support ticket", detail);
  }
  return res.json();
}

// GET /me/support/tickets/{id} (CabinetAuth)
export async function fetchSupportTicket(token: string, id: number): Promise<Ticket> {
  const res = await backendFetch(`/me/support/tickets/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch support ticket");
  }
  return res.json();
}

// POST /me/support/tickets/{id}/messages (CabinetAuth, multipart: text?, image?)
export async function addSupportTicketMessage(token: string, id: number, form: FormData): Promise<Ticket> {
  const res = await backendFetch(`/me/support/tickets/${id}/messages`, {
    method: "POST",
    token,
    body: form,
    timeoutMs: BACKEND_UPLOAD_TIMEOUT_MS,
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to send support ticket message", detail);
  }
  return res.json();
}

// POST /me/support/tickets/{id}/close (CabinetAuth)
export async function closeSupportTicket(token: string, id: number): Promise<Ticket> {
  const res = await backendFetch(`/me/support/tickets/${id}/close`, { method: "POST", token });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to close support ticket", detail);
  }
  return res.json();
}

// GET /me/support/tickets/{id}/messages/{messageId}/images/{imageId} (CabinetAuth) — binary passthrough
export async function fetchSupportTicketImage(token: string, id: number, messageId: number, imageId?: number): Promise<Response> {
  const imagePath = imageId === undefined ? "image" : `images/${imageId}`;
  const res = await backendFetch(`/me/support/tickets/${id}/messages/${messageId}/${imagePath}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch ticket image");
  }
  return res;
}
