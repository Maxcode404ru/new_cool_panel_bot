/** Omit an unchanged source so ordinary plan edits do not redownload it. */
export function planIconInput(source: string | null, previous?: string | null): { icon_source_url?: string | null } {
  return source === previous ? {} : { icon_source_url: source };
}

/**
 * Backend icon download failures use 422 and either mention the icon or use
 * the stable `invalid_plan_location_icon` detail code.
 */
export function isPlanIconRejection(status: number, detail: unknown): boolean {
  return status === 422 && typeof detail === "string" &&
    (detail === "invalid_plan_location_icon" || /\bicon\b/i.test(detail));
}
