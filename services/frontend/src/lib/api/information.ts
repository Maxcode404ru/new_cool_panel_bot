import { backendFetch, BackendError } from "./client";
export { informationMediaUrl } from "@/lib/information-media";

export interface NewsItem {
  id: number;
  body_markdown: string;
  media_asset_id: number | null;
  sent_at: string;
}

export const NEWS_CACHE_TAG = "information-news";

// GET /information/news
export async function fetchNews(page = 1, pageSize = 20): Promise<NewsItem[]> {
  const res = await backendFetch(`/information/news?page=${page}&page_size=${pageSize}`, {
    method: "GET",
    next: { revalidate: 60, tags: [NEWS_CACHE_TAG] },
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch news");
  }
  return res.json();
}

// GET /information/news/{id}
export async function fetchNewsItem(id: number): Promise<NewsItem> {
  const res = await backendFetch(`/information/news/${id}`, {
    method: "GET",
    next: { revalidate: 60, tags: [NEWS_CACHE_TAG] },
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch news item");
  }
  return res.json();
}

export interface PublicFaqItem {
  id: number;
  question: string;
  answer: string;
}

// GET /information/faq?lang=ru|en
export async function fetchPublicFaq(lang: string): Promise<PublicFaqItem[]> {
  const res = await backendFetch(`/information/faq?lang=${lang}`, { method: "GET", next: { revalidate: 300 } });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch FAQ");
  }
  return res.json();
}

export interface PublicDocumentListItem {
  slug: string;
  name: string;
}

// GET /information/documents?lang=ru|en
export async function fetchPublicDocuments(lang: string): Promise<PublicDocumentListItem[]> {
  const res = await backendFetch(`/information/documents?lang=${lang}`, { method: "GET", next: { revalidate: 300 } });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch documents list");
  }
  return res.json();
}

export interface PublicDocumentDetail {
  slug: string;
  name: string;
  body: string;
  updated_at: string;
}

export async function fetchPublicDocumentsWithDetails(lang: string): Promise<PublicDocumentDetail[]> {
  const summaries = await fetchPublicDocuments(lang);
  const details = await Promise.all(summaries.map(({ slug }) => fetchPublicDocument(slug, lang)));
  return details.filter((document): document is PublicDocumentDetail => document !== null);
}

// GET /information/documents/{slug}?lang=ru|en
export async function fetchPublicDocument(slug: string, lang: string): Promise<PublicDocumentDetail | null> {
  const res = await backendFetch(`/information/documents/${slug}?lang=${lang}`, {
    method: "GET",
    next: { revalidate: 300 },
  });
  if (res.status === 404) return null;
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch document");
  }
  return res.json();
}

// GET /information/media/{id} — raw bytes, passed straight through by the
// proxy route below (correct Content-Type comes from the backend response).
export async function fetchInformationMedia(mediaAssetId: number): Promise<Response> {
  const res = await backendFetch(`/information/media/${mediaAssetId}`, { method: "GET", next: { revalidate: 3600 } });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch information media");
  }
  return res;
}
