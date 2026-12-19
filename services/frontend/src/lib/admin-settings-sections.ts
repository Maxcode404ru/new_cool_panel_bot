export const GENERAL_SETTINGS_SECTIONS = ["branding", "auth", "notifications", "updates", "maintenance", "rate-limits", "turnstile"] as const;

export type GeneralSettingsSection = (typeof GENERAL_SETTINGS_SECTIONS)[number];

export function parseGeneralSettingsSection(value: string | null | undefined): GeneralSettingsSection {
  return GENERAL_SETTINGS_SECTIONS.includes(value as GeneralSettingsSection)
    ? (value as GeneralSettingsSection)
    : GENERAL_SETTINGS_SECTIONS[0];
}
