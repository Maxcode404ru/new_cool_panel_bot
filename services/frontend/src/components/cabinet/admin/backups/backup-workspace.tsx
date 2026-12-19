"use client";

import { useEffect, useState } from "react";
import { AdminSectionSidebar, type AdminSectionSidebarItem } from "@/components/cabinet/admin/admin-section-sidebar";
import { BackupStoragePanel } from "@/components/cabinet/admin/backups/backup-storage-panel";
import { BackupIntegrationPanel } from "@/components/cabinet/admin/backups/backup-integration-panel";
import { BackupSettingsPanel } from "@/components/cabinet/admin/backups/backup-settings-panel";
import { PanelSlot } from "@/components/ui/panel-slot";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { parseBackupSection, type BackupSection } from "@/lib/admin-backups";
import type { AdminBackupJob, AdminBackupSettings, AdminBackupStorage } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface BackupWorkspaceProps {
  initialSection: BackupSection;
  initialSettings: AdminBackupSettings | null;
  initialStorages: AdminBackupStorage[] | null;
  initialJobs: AdminBackupJob[] | null;
  t: Translations["admin_backups"];
  lang: Locale;
}

export function BackupWorkspace({
  initialSection,
  initialSettings,
  initialStorages,
  initialJobs,
  t,
  lang,
}: BackupWorkspaceProps) {
  const [section, setSection] = useState(initialSection);
  const [settings, setSettings] = useState(initialSettings);
  const [storages, setStorages] = useState(initialStorages);
  const [jobs, setJobs] = useState(initialJobs);

  useEffect(() => {
    function handlePopState() {
      setSection(parseBackupSection(new URLSearchParams(window.location.search).get("section")));
    }
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  function selectSection(next: BackupSection) {
    if (next === section) return;
    const url = new URL(window.location.href);
    url.searchParams.set("section", next);
    window.history.pushState(window.history.state, "", `${url.pathname}?${url.searchParams.toString()}${url.hash}`);
    setSection(next);
  }

  const items: AdminSectionSidebarItem[] = [
    { href: "/admin/tools/backup?section=storage", label: t.section_storage, icon: "download", active: section === "storage" },
    { href: "/admin/tools/backup?section=integration", label: t.section_integration, icon: "key", active: section === "integration" },
    { href: "/admin/tools/backup?section=settings", label: t.section_settings, icon: "wrench", active: section === "settings" },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t.heading}</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{t.description}</p>
      </div>
      <div className="flex flex-col lg:flex-row items-start gap-6">
        <AdminSectionSidebar
          items={items}
          ariaLabel={t.sidebar_aria_label}
          onNavigate={(href) => {
            const value = new URL(href, window.location.origin).searchParams.get("section");
            if (value) selectSection(parseBackupSection(value));
          }}
        />
        <div className="relative min-w-0 w-full flex-1">
          <PanelSlot active={section === "storage"}>
            <BackupStoragePanel
              settings={settings}
              storages={storages}
              jobs={jobs}
              onJobsChange={setJobs}
              onGoToSettings={() => selectSection("settings")}
              t={t}
              lang={lang}
            />
          </PanelSlot>
          <PanelSlot active={section === "integration"}>
            <Can
              permission="admin.backups.manage"
              fallback={<Card><p className="text-sm text-muted-foreground">{t.permission_denied}</p></Card>}
            >
              <BackupIntegrationPanel
                settings={settings}
                storages={storages}
                onSettingsChange={setSettings}
                onStoragesChange={setStorages}
                t={t}
                lang={lang}
              />
            </Can>
          </PanelSlot>
          <PanelSlot active={section === "settings"}>
            <Can
              permission="admin.backups.manage"
              fallback={<Card><p className="text-sm text-muted-foreground">{t.permission_denied}</p></Card>}
            >
              <BackupSettingsPanel
                settings={settings}
                onSettingsChange={setSettings}
                t={t}
              />
            </Can>
          </PanelSlot>
        </div>
      </div>
    </div>
  );
}
