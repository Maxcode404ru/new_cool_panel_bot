import { AdminSectionSidebar } from "@/components/cabinet/admin/admin-section-sidebar";
import type { Translations } from "@/lib/i18n";

interface MigrationSidebarProps {
  t: Translations["admin_migration"];
}

export function MigrationSidebar({ t }: MigrationSidebarProps) {
  return (
    <AdminSectionSidebar
      ariaLabel={t.sidebar_aria_label}
      items={[{ href: "/admin/tools/db-migration", label: t.nav_bedolaga, icon: "bot", active: true }]}
    />
  );
}
