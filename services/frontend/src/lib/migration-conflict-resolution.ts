import type {
  MigrationConflictActionName,
  MigrationConflictResolutionInput,
  MigrationItemOut,
} from "@/lib/api";

// Order to render actions in, when present — "skip" last since it's the
// no-op fallback and the typed actions are the more informative choice.
const ACTION_DISPLAY_ORDER: MigrationConflictActionName[] = ["select_target", "sync_except_device_limit", "skip"];

export function visibleConflictActions(item: MigrationItemOut): MigrationConflictActionName[] {
  const allowed = new Set(item.allowed_conflict_actions);
  return ACTION_DISPLAY_ORDER.filter((action) => allowed.has(action));
}

export function isValidSelectTargetCandidate(item: MigrationItemOut, userId: number): boolean {
  return (item.conflicting_target_user_ids ?? []).includes(userId);
}

export class InvalidConflictActionError extends Error {}

export function buildConflictResolutionInput(
  item: MigrationItemOut,
  action: MigrationConflictActionName,
  targetUserId?: number
): MigrationConflictResolutionInput {
  if (!item.error_code) {
    throw new InvalidConflictActionError("item has no error_code");
  }
  if (!item.allowed_conflict_actions.includes(action)) {
    throw new InvalidConflictActionError(`action "${action}" is not allowed for this item`);
  }
  if (action === "select_target") {
    if (targetUserId === undefined || !isValidSelectTargetCandidate(item, targetUserId)) {
      throw new InvalidConflictActionError("targetUserId must be one of conflicting_target_user_ids");
    }
    return { code: item.error_code, action, user_id: targetUserId };
  }
  return { code: item.error_code, action };
}
