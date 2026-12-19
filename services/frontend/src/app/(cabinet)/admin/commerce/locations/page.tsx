import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminSquads } from "@/lib/api/admin-plans";
import { getRequestLocale } from "@/lib/i18n-server";
import { LocationsManager } from "@/components/cabinet/admin/locations-manager";

export default async function LocationsPage({ searchParams }: { searchParams: Promise<{ squad?: string }> }) {
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) redirect("/login");
  const squads = await fetchAdminSquads(token).catch(() => null);
  const requestedSquad = (await searchParams).squad;
  const initialSquad = squads?.find((item) => item.id === requestedSquad)?.id ?? squads?.[0]?.id ?? "";
  return <LocationsManager squads={squads} initialSquad={initialSquad} lang={await getRequestLocale()} />;
}
