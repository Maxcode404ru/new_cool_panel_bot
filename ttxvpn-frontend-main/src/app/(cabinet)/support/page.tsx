import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchSupportCategories, fetchSupportTickets } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { isSupportMultiImageEnabled } from "@/lib/support-config";
import { SupportCenter } from "@/components/cabinet/support/support-center";

interface SupportPageProps {
  searchParams: Promise<{ ticket?: string; category?: string }>;
}

export default async function SupportPage({ searchParams: searchParamsPromise }: SupportPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).support;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const ticketParam = Number(searchParams.ticket);
  const initialSelectedId = Number.isInteger(ticketParam) && ticketParam > 0 ? ticketParam : null;
  const initialCategory = typeof searchParams.category === "string" ? searchParams.category : null;

  const [categories, tickets] = await Promise.all([
    fetchSupportCategories(token).catch(handleAuthorizationError),
    fetchSupportTickets(token).catch(handleAuthorizationError),
  ]);

  return (
    <SupportCenter
      initialTickets={tickets ?? []}
      initialSelectedId={initialSelectedId}
      initialCategory={initialCategory}
      categories={categories ?? []}
      t={t}
      lang={lang}
      multiImageEnabled={isSupportMultiImageEnabled()}
    />
  );
}
