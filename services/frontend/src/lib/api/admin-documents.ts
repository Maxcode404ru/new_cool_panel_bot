import { backendFetch, readErrorDetail, BackendError } from "./client";

export interface AdminDocument {
  id: number;
  slug: string;
  name_ru: string;
  name_en: string;
  body_ru: string;
  body_en: string;
  is_default: boolean;
  sort_order: number;
  updated_at: string;
}

export type AdminDocumentInput = Omit<AdminDocument, "id" | "is_default" | "updated_at">;
export type AdminDocumentUpdateInput = Partial<Omit<AdminDocumentInput, "slug">>;

// GET /admin/documents (AdminAuth)
export async function fetchAdminDocuments(token: string): Promise<AdminDocument[]> {
  const res = await backendFetch("/admin/documents", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin documents");
  }
  return res.json();
}

// POST /admin/documents (AdminAuth) — 400 invalid slug format, 409 duplicate slug
export async function createAdminDocument(token: string, input: AdminDocumentInput): Promise<AdminDocument> {
  const res = await backendFetch("/admin/documents", { method: "POST", token, body: JSON.stringify(input) });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create document", detail);
  }
  return res.json();
}

// PATCH /admin/documents/{id} (AdminAuth)
export async function updateAdminDocument(
  token: string,
  id: number,
  input: AdminDocumentUpdateInput
): Promise<AdminDocument> {
  const res = await backendFetch(`/admin/documents/${id}`, { method: "PATCH", token, body: JSON.stringify(input) });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update document");
  }
  return res.json();
}

// DELETE /admin/documents/{id} (AdminAuth) — 409 if is_default
export async function deleteAdminDocument(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/documents/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to delete document", detail);
  }
}
