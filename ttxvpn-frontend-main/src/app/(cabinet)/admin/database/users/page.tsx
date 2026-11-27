import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminUserDbSummary, fetchAdminUsers } from "@/lib/api";
import { redirectIfAuthorizationError } from "@/lib/auth-guard";
import { SummaryBlocks } from "@/components/cabinet/admin/users/summary-blocks";
import { SearchBar } from "@/components/cabinet/admin/users/search-bar";
import { UserList } from "@/components/cabinet/admin/users/user-list";
import { PaginationBar } from "@/components/cabinet/admin/users/pagination-bar";
import { Card } from "@/components/ui/card";

const PAGE_SIZES = [30, 50, 100] as const;

function parsePageSize(raw: string | undefined): number {
  const parsed = Number(raw);
  return (PAGE_SIZES as readonly number[]).includes(parsed) ? parsed : 30;
}

function parsePage(raw: string | undefined): number {
  const parsed = Math.floor(Number(raw));
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1;
}

interface DbUsersPageProps {
  searchParams: Promise<{ q?: string; page?: string; page_size?: string }>;
}

export default async function DbUsersPage({ searchParams: searchParamsPromise }: DbUsersPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_users;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const query = (searchParams.q ?? "").trim();
  const page = parsePage(searchParams.page);
  const pageSize = parsePageSize(searchParams.page_size);

  const [summaryResult, listResult] = await Promise.allSettled([
    fetchAdminUserDbSummary(token),
    fetchAdminUsers(token, { query, page, pageSize }),
  ]);

  await redirectIfAuthorizationError([summaryResult, listResult]);

  const summary = summaryResult.status === "fulfilled" ? summaryResult.value : null;
  const list = listResult.status === "fulfilled" ? listResult.value : null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_users}</h1>

      <SummaryBlocks summary={summary} t={t} />

      <SearchBar query={query} pageSize={pageSize} t={t} />

      <Card padding="sm">
        <UserList items={list?.items ?? null} t={t} />
      </Card>

      {list && (
        <PaginationBar query={query} page={list.page} pageSize={list.page_size} total={list.total} t={t} />
      )}
    </div>
  );
}
