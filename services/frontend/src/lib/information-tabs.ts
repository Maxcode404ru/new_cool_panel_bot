export type InformationTab = "news" | "faq" | "documents";

export function filterVisibleInformationTabs<T extends { key: InformationTab }>(
  tabs: readonly T[],
  visibility?: Partial<Record<InformationTab, boolean>> | null,
): T[] {
  return tabs.filter((tab) => visibility?.[tab.key] ?? true);
}

export function parseInformationTab(raw: string | null | undefined): InformationTab {
  return raw === "faq" || raw === "documents" ? raw : "news";
}

export function resolveInformationDocumentSlug(
  raw: string | null | undefined,
  documents: readonly { slug: string }[]
): string | null {
  if (raw && documents.some((document) => document.slug === raw)) return raw;
  return documents[0]?.slug ?? null;
}
