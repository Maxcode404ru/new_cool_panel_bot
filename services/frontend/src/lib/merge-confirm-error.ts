export type MergeConfirmErrorKey =
  | "merge_provisioning_in_progress"
  | "merge_account_changed_retry"
  | "merge_error";

export const MERGE_PROVISIONING_IN_PROGRESS_DETAIL = "user_provisioning_in_progress";

export function mergeConfirmErrorKey(status: number, detail: unknown): MergeConfirmErrorKey {
  if (status === 409 && detail === MERGE_PROVISIONING_IN_PROGRESS_DETAIL) {
    return "merge_provisioning_in_progress";
  }
  if (status === 409 && detail === "account_changed_retry") {
    return "merge_account_changed_retry";
  }
  return "merge_error";
}

/** Temporary conflicts may clear within the challenge TTL and allow a retry. */
export function shouldKeepMergeChallenge(status: number, detail: unknown): boolean {
  const key = mergeConfirmErrorKey(status, detail);
  return key === "merge_provisioning_in_progress" || key === "merge_account_changed_retry";
}
