import { backendFetch, readErrorDetail, BackendError } from "./client";

export interface ConnectionGuideConfig {
  [key: string]: unknown;
}

export interface ConnectionGuide {
  page_id: string;
  page_name: string;
  requested_locale: string;
  locale: string;
  available_locales: string[];
  subscription_url: string | null;
  subscription_username: string | null;
  config: ConnectionGuideConfig;
}

// GET /me/subscription/connection-guide?locale=ru|en (CabinetAuth)
export async function fetchConnectionGuide(token: string, locale?: "ru" | "en"): Promise<ConnectionGuide> {
  const query = locale ? `?locale=${encodeURIComponent(locale)}` : "";
  const res = await backendFetch(`/me/subscription/connection-guide${query}`, {
    method: "GET",
    token,
    cache: "no-store",
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch connection guide", await readErrorDetail(res));
  }
  return res.json();
}
