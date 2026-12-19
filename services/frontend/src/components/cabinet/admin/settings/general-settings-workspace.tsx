"use client";

import { useEffect, useState } from "react";
import { AuthProvidersPanel } from "@/components/cabinet/admin/auth-providers/auth-providers-panel";
import { SettingsSidebar } from "@/components/cabinet/admin/settings/settings-sidebar";
import { NotificationsSettingsPanel } from "@/components/cabinet/admin/settings/notifications-settings-panel";
import { UpdatesSettingsPanel } from "@/components/cabinet/admin/settings/updates-settings-panel";
import { MaintenanceSettingsPanel } from "@/components/cabinet/admin/settings/maintenance-settings-panel";
import { RateLimitSettingsPanel } from "@/components/cabinet/admin/settings/rate-limit-settings-panel";
import { TurnstileSettingsPanel } from "@/components/cabinet/admin/settings/turnstile-settings-panel";
import { BrandingSettingsPanel } from "@/components/cabinet/admin/settings/branding-settings-panel";
import { PanelSlot } from "@/components/ui/panel-slot";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { parseGeneralSettingsSection, type GeneralSettingsSection } from "@/lib/admin-settings-sections";
import type {
  AdminProviderOut,
  AdminMaintenanceSettings,
  AdminNotificationSettings,
  AdminRateLimitSettings,
  AdminTelegramSettings,
  AdminTurnstileSettings,
  AdminUpdateSettings,
  AdminBrandingSettings,
} from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface GeneralSettingsWorkspaceProps {
  initialSection: GeneralSettingsSection;
  providers: AdminProviderOut[] | null;
  notifications: AdminNotificationSettings | null;
  telegram: AdminTelegramSettings | null;
  categories: string[];
  updates: AdminUpdateSettings | null;
  maintenance: AdminMaintenanceSettings | null;
  rateLimits: AdminRateLimitSettings | null;
  turnstile: AdminTurnstileSettings | null;
  branding: AdminBrandingSettings | null;
  frontendVersion: string;
  lang: Locale;
  t: Translations;
}

function ManageSection({ t, children }: { t: Translations; children: React.ReactNode }) {
  return (
    <Can
      permission="admin.administration.manage"
      fallback={<Card><p className="text-sm text-muted-foreground">{t.admin_settings.permission_denied}</p></Card>}
    >
      {children}
    </Can>
  );
}

export function GeneralSettingsWorkspace({
  initialSection,
  providers,
  notifications,
  telegram,
  categories,
  updates,
  maintenance,
  rateLimits,
  turnstile,
  branding,
  frontendVersion,
  lang,
  t,
}: GeneralSettingsWorkspaceProps) {
  const [section, setSection] = useState(initialSection);

  useEffect(() => {
    function handlePopState() {
      setSection(parseGeneralSettingsSection(new URLSearchParams(window.location.search).get("section")));
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  function selectSection(next: GeneralSettingsSection) {
    if (next === section) return;
    const url = new URL(window.location.href);
    url.searchParams.set("section", next);
    window.history.pushState(window.history.state, "", `${url.pathname}?${url.searchParams.toString()}${url.hash}`);
    setSection(next);
  }

  return (
    <div className="flex flex-col lg:flex-row items-start gap-6">
      <SettingsSidebar active={section} t={t.admin_settings} onSelect={selectSection} />
      <div className="relative min-w-0 w-full flex-1">
        <PanelSlot active={section === "branding"}>
          <BrandingSettingsPanel initialSettings={branding} t={t.admin_settings} />
        </PanelSlot>
        <ManageSection t={t}>
          <PanelSlot active={section === "auth"}>
            <AuthProvidersPanel active={section === "auth"} initialProviders={providers} t={t.admin_auth_providers} />
          </PanelSlot>
          <PanelSlot active={section === "notifications"}>
            <NotificationsSettingsPanel
              active={section === "notifications"}
              initialSettings={notifications}
              initialTelegramSettings={telegram}
              categories={categories}
              t={t.admin_settings}
              supportT={t.admin_support}
            />
          </PanelSlot>
          <PanelSlot active={section === "updates"}>
            <UpdatesSettingsPanel
              active={section === "updates"}
              initialSettings={updates}
              frontendVersion={frontendVersion}
              lang={lang}
              t={t.admin_settings}
            />
          </PanelSlot>
          <PanelSlot active={section === "maintenance"}>
            <MaintenanceSettingsPanel initialSettings={maintenance} t={t.admin_settings} />
          </PanelSlot>
          <PanelSlot active={section === "rate-limits"}>
            <RateLimitSettingsPanel initialSettings={rateLimits} t={t.admin_settings} />
          </PanelSlot>
          <PanelSlot active={section === "turnstile"}>
            <TurnstileSettingsPanel initialSettings={turnstile} t={t.admin_settings} />
          </PanelSlot>
        </ManageSection>
      </div>
    </div>
  );
}
