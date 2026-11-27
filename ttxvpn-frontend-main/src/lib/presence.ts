export type PresenceMode = "sync" | "wait";

export interface PresenceEntry<T> {
  key: string;
  element: T;
  present: boolean;
}

export interface PresenceChild<T> {
  key: string;
  element: T;
}

// ── reconciliation ──

/**
 * Merges the previously rendered entries with the current children.
 * Removed children stay rendered as exiting entries until their key is in
 * `exited`; in `wait` mode new children are held back while any entry exits.
 */
export function reconcilePresence<T>(
  previous: readonly PresenceEntry<T>[],
  next: readonly PresenceChild<T>[],
  mode: PresenceMode,
  exited: ReadonlySet<string>
): PresenceEntry<T>[] {
  const nextByKey = new Map(next.map((child) => [child.key, child]));
  const previousKeys = new Set(previous.map((entry) => entry.key));
  const result: PresenceEntry<T>[] = [];

  for (const entry of previous) {
    const child = nextByKey.get(entry.key);
    if (child) {
      result.push({ key: child.key, element: child.element, present: true });
    } else if (!exited.has(entry.key)) {
      result.push({ key: entry.key, element: entry.element, present: false });
    }
  }

  const exiting = result.some((entry) => !entry.present);
  if (mode === "wait" && exiting) return result;

  next.forEach((child, index) => {
    if (previousKeys.has(child.key)) return;
    const entry = { key: child.key, element: child.element, present: true };
    const anchor = next.slice(0, index).reverse().find((sibling) => result.some((item) => item.key === sibling.key));
    const insertAt = anchor ? result.findIndex((item) => item.key === anchor.key) + 1 : 0;
    result.splice(insertAt, 0, entry);
  });

  return result;
}
