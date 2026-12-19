import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminBackupJobs,
  fetchAdminBackupSettings,
  fetchAdminBackupStorages,
} from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { parseBackupSection } from "@/lib/admin-backups";
import { BackupWorkspace } from "@/components/cabinet/admin/backups/backup-workspace";

interface BackupPageProps {
  searchParams: Promise<{ section?: string }>;
}

export default async function BackupPage({ searchParams: searchParamsPromise }: BackupPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const section = parseBackupSection((await searchParamsPromise).section);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) redirect("/login");

  const [settings, storages, jobs] = await Promise.all([
    fetchAdminBackupSettings(token).catch(handleAuthorizationError),
    fetchAdminBackupStorages(token).catch(handleAuthorizationError),
    fetchAdminBackupJobs(token).catch(handleAuthorizationError),
  ]);

  return (
    <BackupWorkspace
      initialSection={section}
      initialSettings={settings}
      initialStorages={storages}
      initialJobs={jobs}
      t={t.admin_backups}
      lang={lang}
    />
  );
}
