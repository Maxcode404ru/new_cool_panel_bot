"use client";

import { AdminSectionSidebar, type AdminSectionIcon, type AdminSectionSidebarItem } from "@/components/cabinet/admin/admin-section-sidebar";
import type { Translations } from "@/lib/i18n";
import { GENERAL_SETTINGS_SECTIONS, type GeneralSettingsSection } from "@/lib/admin-settings-sections";

interface SettingsSidebarProps {
  active: GeneralSettingsSection;
  t: Translations["admin_settings"];
  onSelect?: (section: GeneralSettingsSection) => void;
}

const ITEMS: { key: GeneralSettingsSection; icon: AdminSectionIcon; labelKey: keyof Translations["admin_settings"]["sidebar"] }[] = [
  { key: "branding", icon: "palette", labelKey: "branding" },
  { key: "auth", icon: "key", labelKey: "authentication" },
  { key: "notifications", icon: "bell", labelKey: "notifications" },
  { key: "updates", icon: "gauge", labelKey: "updates" },
  { key: "maintenance", icon: "wrench", labelKey: "maintenance" },
  { key: "rate-limits", icon: "gauge", labelKey: "rate_limits" },
  { key: "turnstile", icon: "shield", labelKey: "turnstile" },
];

export function SettingsSidebar({ active, t, onSelect }: SettingsSidebarProps) {
  const items: AdminSectionSidebarItem[] = ITEMS.map(({ key, icon, labelKey }) => ({
    key,
    icon,
    label: t.sidebar[labelKey],
    href: `/admin/administration/general-settings?section=${key}`,
    active: active === key,
  }));
  return (
    <AdminSectionSidebar
      items={items}
      ariaLabel={t.sidebar.aria_label}
      onNavigate={onSelect ? (href) => {
        const value = new URL(href, window.location.origin).searchParams.get("section");
        if (value && ITEMS.some((item) => item.key === value)) onSelect(value as GeneralSettingsSection);
      } : undefined}
    />
  );
}
