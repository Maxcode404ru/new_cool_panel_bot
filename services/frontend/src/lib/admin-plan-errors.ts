import { isPlanIconRejection } from "./plan-icon-input.ts";

export type AdminPlanSaveError = "icon_unavailable" | "duplicate_plan_name" | "invalid_plan_name";

/** Map backend plan save rejections to stable proxy error keys. */
export function adminPlanSaveError(status: number, detail: unknown): AdminPlanSaveError | null {
  if (isPlanIconRejection(status, detail)) return "icon_unavailable";
  if (status === 409 && detail === "duplicate_plan_name") return "duplicate_plan_name";
  if (status === 422 && detail === "invalid_plan_name") return "invalid_plan_name";
  return null;
}

export function adminPlanSaveErrorMessage(
  error: unknown,
  translations: {
    icon_download_error: string;
    duplicate_plan_name_error: string;
    invalid_plan_name_error: string;
    save_error: string;
  },
): string {
  switch (error) {
    case "icon_unavailable":
      return translations.icon_download_error;
    case "duplicate_plan_name":
      return translations.duplicate_plan_name_error;
    case "invalid_plan_name":
      return translations.invalid_plan_name_error;
    default:
      return translations.save_error;
  }
}
