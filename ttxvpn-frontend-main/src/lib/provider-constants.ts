export const EXTERNAL_AUTH_PROVIDERS = ["telegram", "google", "yandex", "discord", "github"] as const;
export type ExternalAuthProvider = (typeof EXTERNAL_AUTH_PROVIDERS)[number];
export type LinkableProvider = Exclude<ExternalAuthProvider, "telegram">;

export const PROFILE_EXISTS_SUPPORT_REQUIRED_CODES = {
  telegram: "telegram_profile_exists_support_required",
  google: "google_profile_exists_support_required",
  yandex: "yandex_profile_exists_support_required",
  discord: "discord_profile_exists_support_required",
  github: "github_profile_exists_support_required",
} as const satisfies Record<ExternalAuthProvider, string>;
