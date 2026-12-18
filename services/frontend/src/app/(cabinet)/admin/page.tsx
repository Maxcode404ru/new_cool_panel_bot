import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { hasPermission } from "@/lib/permissions";
import { canAccessAdminPath } from "@/lib/admin-section-permissions";
import {
  fetchAdminUserStats,
  fetchAdminEarningsStats,
  fetchAdminSystemStats,
  fetchAdminHealth,
  fetchAdminSupportPendingCount,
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
  const session = await verifySession(token);
  const permissions = session?.permissions ?? [];
  const can = (key: string) => hasPermission(permissions, key);
  const canAnalytics = can("admin.analytics");
  const canAdministration = can("admin.administration");
  const canSupport = can("admin.support");

  // Only fetch what the session may read; the backend still enforces each
  // request. A permission 403 leaves the card empty instead of failing the
  // whole dashboard (see `handleAuthorizationError`).
  const [userStats, earningsStats, systemStats, health, supportPendingCount] = await Promise.all([
    canAnalytics ? fetchAdminUserStats(token).catch(handleAuthorizationError) : Promise.resolve(null),
    canAnalytics ? fetchAdminEarningsStats(token).catch(handleAuthorizationError) : Promise.resolve(null),
    canAnalytics ? fetchAdminSystemStats(token).catch(handleAuthorizationError) : Promise.resolve(null),
    canAdministration ? fetchAdminHealth(token).catch(handleAuthorizationError) : Promise.resolve(null),
    canSupport ? fetchAdminSupportPendingCount(token).catch(() => 0) : Promise.resolve(0),
  ]);
  const supportPendingLabel = t.support_pending_aria.replace("{count}", String(supportPendingCount));

  const analyticsButtons = [
    { href: "/admin/analytics/statistics", label: t.btn_statistics },
    { href: "/admin/analytics/revenue", label: t.btn_revenue },
    { href: "/admin/analytics/payments", label: t.btn_payments },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const databaseButtons = [
    { href: "/admin/database/users", label: t.btn_users },
    { href: "/admin/security", label: t.btn_security },
    { href: "/admin/database/bulk-actions", label: t.btn_bulk_actions },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const commerceButtons = [
    { href: "/admin/commerce/plans", label: t.btn_plans },
    { href: "/admin/commerce/locations", label: t.btn_locations },
    { href: "/admin/commerce/payment-methods", label: t.btn_payment_methods },
    { href: "/admin/commerce/payment-providers", label: t.btn_payment_providers },
    { href: "/admin/commerce/payment-settings", label: t.btn_payment_settings },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const marketingButtons = [
    { href: "/admin/marketing/promo-codes", label: t.btn_promo_codes },
    { href: "/admin/marketing/promo-offers", label: t.btn_promo_offers },
    { href: "/admin/marketing/ad-campaigns", label: t.btn_ad_campaigns },
    { href: "/admin/marketing/privileges", label: t.btn_privileges_program },
    { href: "/admin/marketing/referral-program", label: t.btn_referral_program },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const contentButtons = [
    { href: "/admin/content/news", label: t.btn_news },
    { href: "/admin/content/info", label: t.btn_info },
    { href: "/admin/content/pinned-messages", label: t.btn_pinned_messages },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const supportButtons = [
    {
      href: "/admin/support",
      label: t.btn_support_tickets,
      ...(supportPendingCount > 0
        ? { indicator: { count: supportPendingCount, label: supportPendingLabel } }
        : {}),
    },
    { href: "/admin/support/statistics", label: t.btn_support_statistics },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const administrationButtons = [
    { href: "/admin/administration/general-settings", label: t.btn_general_settings },
    { href: "/admin/administration/remnawave", label: t.btn_remnawave_settings },
    { href: "/admin/administration/access-roles", label: t.btn_access_roles },
    { href: "/admin/administration/audit-log", label: t.btn_audit_log },
  ].filter((button) => canAccessAdminPath(permissions, button.href));
  const toolsButtons = [
    { href: "/admin/tools/backup", label: t.btn_backup },
    { href: "/admin/tools/restore", label: t.btn_restore },
    { href: "/admin/tools/db-migration", label: t.btn_db_migration },
  ].filter((button) => canAccessAdminPath(permissions, button.href));

  return (
    <div className="space-y-6">
      {(canAnalytics || canAdministration) && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {canAnalytics && <UserStatsCard stats={userStats} t={t} />}
          {canAnalytics && <EarningsCard stats={earningsStats} t={t} />}
          {canAnalytics && <SystemLoadCard stats={systemStats} t={t} lang={lang} />}
          {canAdministration && <HealthMonitorCard status={health} t={t} />}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {analyticsButtons.length > 0 && (
          <CategoryBlock icon="analytics" heading={t.category_analytics} buttons={analyticsButtons} />
        )}
        {databaseButtons.length > 0 && (
          <CategoryBlock icon="database" heading={t.category_database} buttons={databaseButtons} />
        )}
        {commerceButtons.length > 0 && (
          <CategoryBlock icon="commerce" heading={t.category_commerce} buttons={commerceButtons} />
        )}
        {marketingButtons.length > 0 && (
          <CategoryBlock icon="marketing" heading={t.category_marketing} buttons={marketingButtons} />
        )}
        {contentButtons.length > 0 && (
          <CategoryBlock icon="content" heading={t.category_content} buttons={contentButtons} />
        )}
        {supportButtons.length > 0 && (
          <CategoryBlock icon="support" heading={t.category_support} buttons={supportButtons} />
        )}
        {administrationButtons.length > 0 && (
          <CategoryBlock icon="administration" heading={t.category_administration} buttons={administrationButtons} />
        )}
        {toolsButtons.length > 0 && (
          <CategoryBlock icon="tools" heading={t.category_tools} buttons={toolsButtons} />
        )}
      </div>
    </div>
  );
}
