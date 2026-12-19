import { formatDate } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetProfile } from "@/lib/api";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card } from "@/components/ui/card";
import { ASSETS } from "@/lib/assets";
import { profileAvatarInitial, profileAvatarUrl } from "@/lib/profile-avatar";
import { UserAvatar } from "@/components/cabinet/user-avatar";
import { MaintenanceActionLink } from "@/components/cabinet/dashboard/maintenance-action-link";

interface UserInfoCardProps {
  profile: CabinetProfile;
  t: Translations["dashboard"];
  lang: Locale;
  maintenanceLocked: boolean;
}

export function UserInfoCard({ profile, t, lang, maintenanceLocked }: UserInfoCardProps) {
  const displayName = [profile.first_name, profile.last_name].filter(Boolean).join(" ") || profile.username || "—";
  const avatarUrl = profileAvatarUrl(profile.photo_url);
  const initial = profileAvatarInitial(profile, displayName);
  const supportClassName = buttonVariants({ variant: "secondary", size: "sm", className: "w-full" });
  const profileClassName = buttonVariants({ variant: "primary", size: "sm", className: "w-full" });

  return (
    <Card className="lg:flex lg:items-center lg:gap-6">
      <div className="flex items-center gap-3 lg:w-60 lg:shrink-0">
        <UserAvatar photoUrl={avatarUrl} initial={initial} />
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <img src={ASSETS.navProfile} alt="" width={20} height={20} className="h-5 w-5 shrink-0 object-contain theme-adaptive-icon" />
            {t.user_info_heading}
          </h2>
          <p className="mt-1 truncate text-sm font-medium" title={displayName}>
            {displayName}
          </p>
          {profile.username && (
            <p className="truncate text-xs text-muted-foreground" title={`@${profile.username}`}>
              @{profile.username}
            </p>
          )}
        </div>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-border/60 pt-4 text-sm sm:grid-cols-3 lg:mt-0 lg:flex-1 lg:border-t-0 lg:pt-0">
        <div className="min-w-0">
          <dt className="text-xs text-muted-foreground">{t.email_label}</dt>
          <dd className="mt-0.5 truncate font-medium" title={profile.email ?? undefined}>
            {profile.email ?? "—"}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted-foreground">{t.telegram_id_label}</dt>
          <dd className="mt-0.5 truncate font-medium">{profile.telegram_id ?? "—"}</dd>
        </div>
        <div className="col-span-2 min-w-0 sm:col-span-1">
          <dt className="text-xs text-muted-foreground">{t.registered_label}</dt>
          <dd className="mt-0.5 truncate font-medium">{formatDate(profile.registered_at, lang)}</dd>
        </div>
      </dl>

      <div className="mt-4 flex flex-col items-stretch gap-2 sm:flex-row lg:mt-0 lg:w-44 lg:shrink-0 lg:flex-col">
        <MaintenanceActionLink href="/support" disabled={maintenanceLocked} className={supportClassName}>
          {t.support_button}
        </MaintenanceActionLink>
        <MaintenanceActionLink href="/profile" disabled={maintenanceLocked} className={profileClassName}>
          {t.my_profile_button}
        </MaintenanceActionLink>
      </div>
    </Card>
  );
}
