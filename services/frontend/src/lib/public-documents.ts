export const LEGAL_DOCUMENT_SLUGS = ["terms", "privacy"] as const;
export type LegalDocumentSlug = (typeof LEGAL_DOCUMENT_SLUGS)[number];

const LEGAL_DOCUMENT_PATHS: Record<LegalDocumentSlug, "/terms" | "/privacy"> = {
  terms: "/terms",
  privacy: "/privacy",
};

export function isLegalDocumentSlug(slug: string): slug is LegalDocumentSlug {
  return (LEGAL_DOCUMENT_SLUGS as readonly string[]).includes(slug);
}

/** Canonical public URL for a backend document slug. */
export function publicDocumentPath(slug: string): string {
  if (isLegalDocumentSlug(slug)) return LEGAL_DOCUMENT_PATHS[slug];
  return `/documents/${encodeURIComponent(slug)}`;
}
