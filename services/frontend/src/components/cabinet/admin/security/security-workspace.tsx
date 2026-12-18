"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { PanelSlot } from "@/components/ui/panel-slot";
import { SecuritySidebar } from "@/components/cabinet/admin/security/security-sidebar";
import { SubscriptionAbusePanel } from "@/components/cabinet/admin/subscription-abuse/subscription-abuse-panel";
import { parseSecuritySection, type SecuritySection } from "@/lib/security-sections";
import {
  SUBSCRIPTION_ABUSE_PATH,
  SUBSCRIPTION_ABUSE_SECTION,
  type SubscriptionAbuseFilter,
} from "@/lib/subscription-abuse-query";
import type { SubscriptionAbuseAlertList } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface SecurityWorkspaceProps {
  initialSection: SecuritySection;
  list: SubscriptionAbuseAlertList | null;
  statusFilter: SubscriptionAbuseFilter;
  lang: Locale;
  t: Translations["admin_security"];
  abuseT: Translations["admin_subscription_abuse"];
}

export function SecurityWorkspace({
  initialSection,
  list,
  statusFilter,
  lang,
  t,
  abuseT,
}: SecurityWorkspaceProps) {
  const [section, setSection] = useState(initialSection);

  useEffect(() => {
    function handlePopState() {
      setSection(parseSecuritySection(new URLSearchParams(window.location.search).get("section")));
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  function selectSection(next: SecuritySection) {
    if (next === section) return;
    const url = new URL(window.location.href);
    url.searchParams.set("section", next);
    window.history.pushState(window.history.state, "", `${url.pathname}?${url.searchParams.toString()}${url.hash}`);
    setSection(next);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t.heading}</h1>
        <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.description}</p>
      </div>
      <div className="flex flex-col items-start gap-6 lg:flex-row">
        <SecuritySidebar active={section} t={t} onSelect={selectSection} />
        <div className="relative min-w-0 w-full flex-1">
          <PanelSlot active={section === "anti-sharing"}>
            <SubscriptionAbusePanel
              list={list}
              statusFilter={statusFilter}
              t={abuseT}
              lang={lang}
              basePath={SUBSCRIPTION_ABUSE_PATH}
              extraParams={{ section: SUBSCRIPTION_ABUSE_SECTION }}
            />
          </PanelSlot>
          <PanelSlot active={section === "torrents"}>
            <Card padding="sm" className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-semibold">{t.torrents_title}</h2>
                <Badge variant="muted">{t.torrents_badge}</Badge>
              </div>
              <p className="text-sm text-muted-foreground">{t.torrents_description}</p>
              <p className="text-xs text-muted-foreground/70">{t.torrents_note}</p>
            </Card>
          </PanelSlot>
        </div>
      </div>
    </div>
  );
}
