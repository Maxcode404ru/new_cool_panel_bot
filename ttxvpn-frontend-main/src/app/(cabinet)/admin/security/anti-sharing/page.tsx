import { redirect } from "next/navigation";
import { SECURITY_PATH } from "@/lib/security-sections";
import { SUBSCRIPTION_ABUSE_SECTION } from "@/lib/subscription-abuse-query";

interface LegacyAntiSharingPageProps {
  searchParams: Promise<{ status?: string; page?: string }>;
}

export default async function LegacyAntiSharingPage({
  searchParams: searchParamsPromise,
}: LegacyAntiSharingPageProps) {
  const searchParams = await searchParamsPromise;
  const query = new URLSearchParams({ section: SUBSCRIPTION_ABUSE_SECTION });
  if (searchParams.status) query.set("status", searchParams.status);
  if (searchParams.page) query.set("page", searchParams.page);
  redirect(`${SECURITY_PATH}?${query.toString()}`);
}
