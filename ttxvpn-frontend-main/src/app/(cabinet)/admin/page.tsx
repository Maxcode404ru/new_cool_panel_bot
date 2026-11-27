import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminUserStats,
  fetchAdminEarningsStats,
  fetchAdminSystemStats,
  fetchAdminHealth,
} from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { UserStatsCard } from "@/components/cabinet/admin/user-stats-card";
import { EarningsCard } from "@/components/cabinet/admin/earnings-card";
import { SystemLoadCard } from "@/components/cabinet/admin/system-load-card";
import { HealthMonitorCard } from "@/components/cabinet/admin/health-monitor-card";
import { CategoryBlock } from "@/components/cabinet/admin/category-block";

export default async function AdminPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [userStats, earningsStats, systemStats, health] = await Promise.all([
    fetchAdminUserStats(token).catch(handleAuthorizationError),
    fetchAdminEarningsStats(token).catch(handleAuthorizationError),
    fetchAdminSystemStats(token).catch(handleAuthorizationError),
    fetchAdminHealth(token).catch(handleAuthorizationError),
  ]);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <UserStatsCard stats={userStats} t={t} />
        <EarningsCard stats={earningsStats} t={t} />
        <SystemLoadCard stats={systemStats} t={t} lang={lang} />
        <HealthMonitorCard status={health} t={t} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <CategoryBlock
          icon="analytics"
          heading={t.category_analytics}
          buttons={[
            { href: "/admin/analytics/statistics", label: t.btn_statistics },
            { href: "/admin/analytics/revenue", label: t.btn_revenue },
            { href: "/admin/analytics/payments", label: t.btn_payments },
          ]}
        />
        <CategoryBlock
          icon="database"
          heading={t.category_database}
          buttons={[
            { href: "/admin/database/users", label: t.btn_users },
            { href: "/admin/security", label: t.btn_security },
            { href: "/admin/database/bulk-actions", label: t.btn_bulk_actions },
          ]}
        />
        <CategoryBlock
          icon="commerce"
          heading={t.category_commerce}
          buttons={[
            { href: "/admin/commerce/plans", label: t.btn_plans },
            { href: "/admin/commerce/payment-methods", label: t.btn_payment_methods },
            { href: "/admin/commerce/payment-providers", label: t.btn_payment_providers },
            { href: "/admin/commerce/payment-settings", label: t.btn_payment_settings },
          ]}
        />
        <CategoryBlock
          icon="marketing"
          heading={t.category_marketing}
          buttons={[
            { href: "/admin/marketing/promo-codes", label: t.btn_promo_codes },
            { href: "/admin/marketing/promo-offers", label: t.btn_promo_offers },
            { href: "/admin/marketing/ad-campaigns", label: t.btn_ad_campaigns },
            { href: "/admin/marketing/privileges", label: t.btn_privileges_program },
            { href: "/admin/marketing/referral-program", label: t.btn_referral_program },
          ]}
        />
        <CategoryBlock
          icon="content"
          heading={t.category_content}
          buttons={[
            { href: "/admin/content/news", label: t.btn_news },
            { href: "/admin/content/info", label: t.btn_info },
            { href: "/admin/content/pinned-messages", label: t.btn_pinned_messages },
          ]}
        />
        <CategoryBlock
          icon="support"
          heading={t.category_support}
          buttons={[
            { href: "/admin/support", label: t.btn_support_tickets },
            { href: "/admin/support/statistics", label: t.btn_support_statistics },
          ]}
        />
        <CategoryBlock
          icon="administration"
          heading={t.category_administration}
          buttons={[
            { href: "/admin/administration/general-settings", label: t.btn_general_settings },
            { href: "/admin/administration/remnawave", label: t.btn_remnawave_settings },
            { href: "/admin/administration/access-roles", label: t.btn_access_roles },
            { href: "/admin/administration/audit-log", label: t.btn_audit_log },
          ]}
        />
        <CategoryBlock
          icon="tools"
          heading={t.category_tools}
          buttons={[
            { href: "/admin/tools/backup", label: t.btn_backup },
            { href: "/admin/tools/restore", label: t.btn_restore },
            { href: "/admin/tools/s3-storage", label: t.btn_s3_storage },
            { href: "/admin/tools/db-migration", label: t.btn_db_migration },
          ]}
        />
      </div>
    </div>
  );
}
