export const SECURITY_SECTIONS = ["anti-sharing", "torrents"] as const;

export type SecuritySection = (typeof SECURITY_SECTIONS)[number];

export const DEFAULT_SECURITY_SECTION: SecuritySection = "anti-sharing";

export const SECURITY_PATH = "/admin/security";

export function parseSecuritySection(value: string | null | undefined): SecuritySection {
  return SECURITY_SECTIONS.includes(value as SecuritySection)
    ? (value as SecuritySection)
    : DEFAULT_SECURITY_SECTION;
}

export function securityHref(section: SecuritySection): string {
  return `${SECURITY_PATH}?section=${section}`;
}
