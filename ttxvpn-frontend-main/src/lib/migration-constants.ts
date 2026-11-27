export const MIGRATION_PROVIDER_CATEGORIES = [
  "telegram",
  "google",
  "yandex",
  "discord",
  "other_unknown",
] as const;
export type MigrationProviderCategory = (typeof MIGRATION_PROVIDER_CATEGORIES)[number];
