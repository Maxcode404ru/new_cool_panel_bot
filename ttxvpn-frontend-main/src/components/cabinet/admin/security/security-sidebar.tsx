"use client";

import {
  AdminSectionSidebar,
  type AdminSectionSidebarItem,
} from "@/components/cabinet/admin/admin-section-sidebar";
import { parseSecuritySection, securityHref, type SecuritySection } from "@/lib/security-sections";
import type { Translations } from "@/lib/i18n";

interface SecuritySidebarProps {
  active: SecuritySection;
  t: Translations["admin_security"];
  onSelect: (section: SecuritySection) => void;
}

export function SecuritySidebar({ active, t, onSelect }: SecuritySidebarProps) {
  const items: AdminSectionSidebarItem[] = [
    {
      href: securityHref("anti-sharing"),
      label: t.anti_sharing_title,
      icon: "shield",
      active: active === "anti-sharing",
    },
    {
      href: securityHref("torrents"),
      label: t.torrents_title,
      icon: "download",
      active: active === "torrents",
    },
  ];

  return (
    <AdminSectionSidebar
      items={items}
      ariaLabel={t.sidebar_aria_label}
      onNavigate={(href) => {
        const value = new URL(href, window.location.origin).searchParams.get("section");
        if (value) onSelect(parseSecuritySection(value));
      }}
    />
  );
}
