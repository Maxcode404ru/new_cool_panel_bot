import { cookies } from "next/headers";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPlans, fetchMigrationSession } from "@/lib/api";
import { MigrationWizard } from "@/components/cabinet/admin/migration/migration-wizard";
import { MigrationSidebar } from "@/components/cabinet/admin/migration/migration-sidebar";

interface DbMigrationPageProps {
  searchParams: Promise<{ session?: string }>;
}

export default async function DbMigrationPage({ searchParams: searchParamsPromise }: DbMigrationPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const searchParams = await searchParamsPromise;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const plans = token ? await fetchAdminPlans(token).catch(() => []) : [];

  const sessionId = searchParams.session ? Number(searchParams.session) : null;
  let initialSession = null;
  let initialSessionMissing = false;
  if (sessionId && token) {
    initialSession = await fetchMigrationSession(token, sessionId).catch(() => null);
    initialSessionMissing = initialSession === null;
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_db_migration}</h1>
      <div className="flex flex-col lg:flex-row gap-6 items-start">
        <MigrationSidebar t={t.admin_migration} />
        <div className="min-w-0 flex-1 w-full">
          <MigrationWizard
            initialSession={initialSession}
            initialSessionMissing={initialSessionMissing}
            plans={plans}
            t={t.admin_migration}
            lang={lang}
          />
        </div>
      </div>
    </div>
  );
}
