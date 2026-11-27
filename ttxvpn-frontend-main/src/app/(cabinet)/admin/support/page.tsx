import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminSupportCategories,
  fetchAdminSupportTickets,
  fetchAdminSupportTicket,
  type AdminTicket,
} from "@/lib/api";
import { redirectIfAuthorizationError } from "@/lib/auth-guard";
import { isSupportMultiImageEnabled } from "@/lib/support-config";
import { AdminSupportCenter } from "@/components/cabinet/admin/support/admin-support-center";

const OPEN_PAGE_SIZE = 50;

interface AdminSupportPageProps {
  searchParams: Promise<{ ticket?: string }>;
}

export default async function AdminSupportPage({ searchParams: searchParamsPromise }: AdminSupportPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_support;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const ticketParam = Number(searchParams.ticket);
  const initialSelectedId = Number.isInteger(ticketParam) && ticketParam > 0 ? ticketParam : null;

  const [categoriesResult, openResult, closedTotalResult] = await Promise.allSettled([
    fetchAdminSupportCategories(token),
    fetchAdminSupportTickets(token, { status: "open", page: 1, pageSize: OPEN_PAGE_SIZE }),
    fetchAdminSupportTickets(token, { status: "closed", page: 1, pageSize: 1 }),
  ]);

  await redirectIfAuthorizationError([categoriesResult, openResult, closedTotalResult]);

  const categories = categoriesResult.status === "fulfilled" ? categoriesResult.value : [];
  const openTickets = openResult.status === "fulfilled" ? openResult.value.items : [];
  const closedTotal = closedTotalResult.status === "fulfilled" ? closedTotalResult.value.total : 0;

  let initialSelectedTicket: AdminTicket | null = null;
  if (initialSelectedId !== null && !openTickets.some((ticket) => ticket.id === initialSelectedId)) {
    initialSelectedTicket = await fetchAdminSupportTicket(token, initialSelectedId).catch(() => null);
  }

  return (
    <AdminSupportCenter
      initialOpenTickets={openTickets}
      initialClosedTotal={closedTotal}
      initialSelectedId={initialSelectedId}
      initialSelectedTicket={initialSelectedTicket}
      categories={categories}
      t={t}
      lang={lang}
      multiImageEnabled={isSupportMultiImageEnabled()}
    />
  );
}
