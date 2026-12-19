"use client";

import { useCallback, useEffect, useState } from "react";
import { formatDate } from "@/lib/format";
import { informationMediaUrl } from "@/lib/information-media";
import { buttonVariants } from "@/components/ui/button-variants";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { InformationTabNav } from "@/components/information/information-tab-nav";
import {
  filterVisibleInformationTabs,
  parseInformationTab,
  resolveInformationDocumentSlug,
  type InformationTab,
} from "@/lib/information-tabs";
import type { Translations, Locale } from "@/lib/i18n";
import type { NewsItem, PublicFaqItem, PublicDocumentDetail } from "@/lib/api";
import type { AdminInformationVisibility } from "@/lib/api";
import { cardVariants } from "@/components/ui/card";
import { Presence, Reveal } from "@/components/ui/presence";
import { SWAP_TRANSITION } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { LocalizedNewsTimestamp } from "@/components/information/localized-news-timestamp";

interface InformationTabsProps {
  tab: InformationTab;
  basePath: string;
  initialDocumentSlug?: string | null;
  news: NewsItem[] | null;
  faq: PublicFaqItem[] | null;
  documents: PublicDocumentDetail[] | null;
  lang: Locale;
  t: Translations["information"];
  visibility?: Pick<AdminInformationVisibility, "news" | "faq" | "documents">;
}

const ALL_SECTIONS_VISIBLE = { news: true, faq: true, documents: true } as const;
const DOCUMENT_ENTER = { opacity: 0, y: 8 };
const DOCUMENT_REST = { opacity: 1, y: 0 };
const DOCUMENT_EXIT = { opacity: 0, y: -8 };

export function InformationTabs({
  tab,
  basePath,
  initialDocumentSlug,
  news,
  faq,
  documents,
  lang,
  t,
  visibility,
}: InformationTabsProps) {
  const sectionVisibility = visibility ?? ALL_SECTIONS_VISIBLE;
  const allTabs = ([
    { key: "news", label: t.tab_news },
    { key: "faq", label: t.tab_faq },
    { key: "documents", label: t.tab_documents },
  ] as { key: InformationTab; label: string }[]);
  const tabs = filterVisibleInformationTabs(allTabs, sectionVisibility);
  const fallbackTab = tabs[0]?.key ?? tab;
  const [activeTab, setActiveTab] = useState<InformationTab>(sectionVisibility[tab] ? tab : fallbackTab);
  const [selectedDocumentSlug, setSelectedDocumentSlug] = useState(() =>
    resolveInformationDocumentSlug(initialDocumentSlug, documents ?? [])
  );
  const selectedDocument = documents?.find((document) => document.slug === selectedDocumentSlug) ?? null;

  useEffect(() => {
    const handlePopState = () => {
      const params = new URLSearchParams(window.location.search);
      const requested = parseInformationTab(params.get("tab") ?? (params.get("document") ? "documents" : undefined));
      setActiveTab(sectionVisibility[requested] ? requested : fallbackTab);
      setSelectedDocumentSlug(resolveInformationDocumentSlug(params.get("document"), documents ?? []));
    };

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [documents, fallbackTab, sectionVisibility]);

  useEffect(() => {
    setActiveTab(sectionVisibility[tab] ? tab : fallbackTab);
    setSelectedDocumentSlug(resolveInformationDocumentSlug(initialDocumentSlug, documents ?? []));
  }, [documents, fallbackTab, initialDocumentSlug, sectionVisibility, tab]);

  const handleTabChange = useCallback(
    (nextTab: InformationTab) => {
      if (!sectionVisibility[nextTab]) return;
      const nextDocumentSlug =
        nextTab === "documents"
          ? resolveInformationDocumentSlug(selectedDocumentSlug, documents ?? [])
          : null;
      setActiveTab(nextTab);
      setSelectedDocumentSlug(nextDocumentSlug);

      const nextUrl = new URL(window.location.href);
      nextUrl.pathname = basePath;
      nextUrl.searchParams.set("tab", nextTab);
      if (nextDocumentSlug) {
        nextUrl.searchParams.set("document", nextDocumentSlug);
      } else {
        nextUrl.searchParams.delete("document");
      }
      window.history.pushState(window.history.state, "", `${nextUrl.pathname}?${nextUrl.searchParams.toString()}${nextUrl.hash}`);
    },
    [basePath, documents, sectionVisibility, selectedDocumentSlug]
  );

  const handleDocumentChange = useCallback(
    (nextDocumentSlug: string) => {
      if (!documents?.some((document) => document.slug === nextDocumentSlug)) return;
      setSelectedDocumentSlug(nextDocumentSlug);

      const nextUrl = new URL(window.location.href);
      nextUrl.pathname = basePath;
      nextUrl.searchParams.set("tab", "documents");
      nextUrl.searchParams.set("document", nextDocumentSlug);
      window.history.pushState(window.history.state, "", `${nextUrl.pathname}?${nextUrl.searchParams.toString()}${nextUrl.hash}`);
    },
    [basePath, documents]
  );

  return (
    <div>
      {tabs.length > 0 && <InformationTabNav tab={activeTab} tabs={tabs} onTabChange={handleTabChange} />}

      {tabs.length === 0 && <p className="text-sm text-muted-foreground">{t.no_sections}</p>}

      {tabs.length > 0 && activeTab === "news" &&
        (news === null ? (
          <p className="text-sm text-muted-foreground">{t.unavailable}</p>
        ) : news.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t.news_empty}</p>
        ) : (
          <div className="space-y-4">
            {news.map((item) => (
              <div key={item.id} className={cardVariants()}>
                {item.media_asset_id !== null && (
                  <div className="mb-4 flex h-80 w-full items-center justify-center overflow-hidden rounded-lg bg-background/40">
                    <img
                      src={informationMediaUrl(item.media_asset_id)}
                      alt=""
                      className="block h-full w-full object-contain object-center"
                    />
                  </div>
                )}
                {item.media_asset_id !== null && <div className="mb-4 border-t border-border/60" />}
                <MarkdownContent className="text-center text-sm leading-relaxed">{item.body_markdown}</MarkdownContent>
                <p className="mt-3 text-center text-xs text-muted-foreground">
                  <LocalizedNewsTimestamp iso={item.sent_at} />
                </p>
              </div>
            ))}
          </div>
        ))}

      {tabs.length > 0 && activeTab === "faq" &&
        (faq === null ? (
          <p className="text-sm text-muted-foreground">{t.unavailable}</p>
        ) : faq.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t.faq_empty}</p>
        ) : (
          <div className="space-y-3">
            {faq.map((item) => (
              <div key={item.id} className="bg-muted/90 border border-border rounded-lg p-4">
                <p className="text-sm font-semibold mb-1.5">{item.question}</p>
                <MarkdownContent className="text-sm text-muted-foreground leading-relaxed">{item.answer}</MarkdownContent>
              </div>
            ))}
          </div>
        ))}

      {tabs.length > 0 && activeTab === "documents" &&
        (documents === null ? (
          <p className="text-sm text-muted-foreground">{t.unavailable}</p>
        ) : documents.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t.documents_empty}</p>
        ) : (
          <div className="space-y-4">
            <div className="flex min-w-0 gap-2 overflow-x-auto px-1 pb-1" role="tablist" aria-label={t.tab_documents}>
              {documents.map((doc) => {
                const active = doc.slug === selectedDocumentSlug;
                return (
                  <button
                    key={doc.slug}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => handleDocumentChange(doc.slug)}
                    className={buttonVariants({
                      variant: "secondary",
                      size: "sm",
                      className: cn(
                        "shrink-0 whitespace-nowrap active:translate-y-0",
                        active ? "border-accent-mid bg-muted text-foreground" : "text-muted-foreground"
                      ),
                    })}
                  >
                    {doc.name}
                  </button>
                );
              })}
            </div>

            <Presence mode="wait" initial={false}>
              {selectedDocument && (
                <Reveal
                  as="article"
                  key={selectedDocument.slug}
                  from={DOCUMENT_ENTER}
                  to={DOCUMENT_REST}
                  exit={DOCUMENT_EXIT}
                  transition={SWAP_TRANSITION}
                  className={cardVariants({ className: "min-w-0 text-sm leading-relaxed" })}
                >
                  <h2 className="mb-2 text-base font-semibold">{selectedDocument.name}</h2>
                  <p className="mb-6 text-xs text-muted-foreground">
                    {t.updated_label} {formatDate(selectedDocument.updated_at, lang)}
                  </p>
                  <MarkdownContent>{selectedDocument.body}</MarkdownContent>
                </Reveal>
              )}
            </Presence>
          </div>
        ))}
    </div>
  );
}
