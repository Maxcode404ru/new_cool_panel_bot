import { redirect } from "next/navigation";
import { SECURITY_PATH } from "@/lib/security-sections";
import { SUBSCRIPTION_ABUSE_SECTION } from "@/lib/subscription-abuse-query";

interface LegacySubscriptionAbusePageProps {
  searchParams: Promise<{ status?: string; page?: string }>;
}

export default async function LegacySubscriptionAbusePage({
  searchParams: searchParamsPromise,
}: LegacySubscriptionAbusePageProps) {
  const searchParams = await searchParamsPromise;
  const query = new URLSearchParams({ section: SUBSCRIPTION_ABUSE_SECTION });
  if (searchParams.status) query.set("status", searchParams.status);
  if (searchParams.page) query.set("page", searchParams.page);
  redirect(`${SECURITY_PATH}?${query.toString()}`);
}
