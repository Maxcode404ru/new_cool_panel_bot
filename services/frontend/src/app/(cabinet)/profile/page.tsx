import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchMe, fetchIntegrations, fetchAuthProviders } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { MERGE_CHALLENGE_COOKIE, parseMergeChallengeCookie } from "@/lib/merge-challenge";
import { ProfileView } from "@/components/cabinet/profile/profile-view";

interface ProfilePageProps {
  searchParams: Promise<{ linked?: string; integration_error?: string; merge_pending?: string }>;
}

export default async function ProfilePage({ searchParams: searchParamsPromise }: ProfilePageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const searchParams = await searchParamsPromise;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [profile, integrations, providers] = await Promise.all([
    fetchMe(token, lang).catch(handleAuthorizationError),
    fetchIntegrations(token).catch(() => null),
    fetchAuthProviders().catch(() => []),
  ]);
  if (!profile) {
    return null;
  }

  const pendingMerge = searchParams.merge_pending
    ? parseMergeChallengeCookie((await cookies()).get(MERGE_CHALLENGE_COOKIE)?.value)
    : null;

  return (
    <ProfileView
      profile={profile}
      initialIntegrations={integrations}
      providers={providers}
      linkedProvider={searchParams.linked ?? null}
      integrationError={searchParams.integration_error ?? null}
      pendingMergeProvider={pendingMerge?.provider ?? null}
      t={t.profile}
      lang={lang}
    />
  );
}
