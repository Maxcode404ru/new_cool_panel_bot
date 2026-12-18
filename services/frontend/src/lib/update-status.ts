export type VersionStatus = "current" | "outdated" | "legacy" | "ahead" | "unknown";

const VERSION_STATUSES: readonly VersionStatus[] = ["current", "outdated", "legacy", "ahead", "unknown"];

const UPDATE_ERROR_CODES: ReadonlySet<string> = new Set([
  "update_settings_conflict",
  "github_auth_failed",
  "github_token_required",
  "github_repository_unavailable",
  "github_response_invalid",
  "github_unavailable",
  "telegram_delivery_failed",
  "notification_disabled",
]);

export const UPDATE_RUNBOOK_REFERENCE = "docs/releases.md";

export function normalizeVersionStatus(value: unknown): VersionStatus {
  return typeof value === "string" && (VERSION_STATUSES as readonly string[]).includes(value)
    ? (value as VersionStatus)
    : "unknown";
}

export function isMixedVersionSet(
  statuses: VersionStatus[],
  versions: Array<string | null | undefined> = [],
): boolean {
  if (new Set(statuses.map(normalizeVersionStatus)).size > 1) {
    return true;
  }
  const distinctVersions = new Set(
    versions.map((version) => (typeof version === "string" && version.trim() ? version.trim() : "unknown")),
  );
  return distinctVersions.size > 1;
}

export function updateErrorCode(error: string | null | undefined): string | null {
  const value = typeof error === "string" ? error.trim() : "";
  return UPDATE_ERROR_CODES.has(value) ? value : null;
}
