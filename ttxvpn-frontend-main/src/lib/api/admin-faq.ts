import { backendFetch, BackendError } from "./client";

export interface AdminFaqItem {
  id: number;
  question_ru: string;
  question_en: string;
  answer_ru: string;
  answer_en: string;
  sort_order: number;
  is_active: boolean;
}

export type AdminFaqInput = Omit<AdminFaqItem, "id">;

// GET /admin/faq (AdminAuth)
export async function fetchAdminFaq(token: string): Promise<AdminFaqItem[]> {
  const res = await backendFetch("/admin/faq", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin FAQ");
  }
  return res.json();
}

// POST /admin/faq (AdminAuth)
export async function createAdminFaq(token: string, input: AdminFaqInput): Promise<AdminFaqItem> {
  const res = await backendFetch("/admin/faq", { method: "POST", token, body: JSON.stringify(input) });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to create FAQ item");
  }
  return res.json();
}

// PATCH /admin/faq/{id} (AdminAuth)
export async function updateAdminFaq(token: string, id: number, input: Partial<AdminFaqInput>): Promise<AdminFaqItem> {
  const res = await backendFetch(`/admin/faq/${id}`, { method: "PATCH", token, body: JSON.stringify(input) });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update FAQ item");
  }
  return res.json();
}

// DELETE /admin/faq/{id} (AdminAuth)
export async function deleteAdminFaq(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/faq/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to delete FAQ item");
  }
}
