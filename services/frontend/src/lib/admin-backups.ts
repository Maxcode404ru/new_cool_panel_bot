import type { AdminBackupFilePage } from "@/lib/api/admin-backups";

export const BACKUP_SECTIONS = ["storage", "integration", "settings"] as const;

export type BackupSection = (typeof BACKUP_SECTIONS)[number];

export function parseBackupSection(value: string | null | undefined): BackupSection {
  return BACKUP_SECTIONS.includes(value as BackupSection)
    ? (value as BackupSection)
    : BACKUP_SECTIONS[0];
}

export function isValidBackupTime(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(value.trim());
}

function parseBoundedInteger(value: string, minimum: number, maximum: number): number | null {
  const normalized = value.trim();
  if (!/^\d+$/.test(normalized)) return null;
  const parsed = Number(normalized);
  return Number.isSafeInteger(parsed) && parsed >= minimum && parsed <= maximum ? parsed : null;
}

export function parseBackupRetention(value: string): number | null {
  return parseBoundedInteger(value, 0, 36500);
}

export function parseBackupCompression(value: string): number | null {
  return parseBoundedInteger(value, 0, 9);
}

/**
 * Generates a 256-bit password from the Web Crypto API. Hex output stays within
 * the backend's 1024-character password field and has no shell-sensitive
 * characters to complicate an operator handoff.
 */
export function generateBackupPassword(byteLength = 32): string {
  if (!Number.isInteger(byteLength) || byteLength < 32) {
    throw new Error("backup password requires at least 32 random bytes");
  }
  const bytes = new Uint8Array(byteLength);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/**
 * S3 listings can return a page with no recognised managed objects but still
 * carry a continuation token (legacy or foreign prefix entries). Follow those
 * empty pages until a visible page or the end of the listing is reached.
 */
export async function followBackupFileCursor(
  load: (cursor: string | null) => Promise<AdminBackupFilePage>,
  cursor: string | null = null,
  maxEmptyPages = 20,
): Promise<AdminBackupFilePage> {
  const seen = new Set<string>();
  let next = cursor;
  let emptyPages = 0;

  while (true) {
    if (next) {
      if (seen.has(next)) return { items: [], next_cursor: next };
      seen.add(next);
    }
    const page = await load(next);
    if (page.items.length > 0 || !page.next_cursor) return page;
    next = page.next_cursor;
    emptyPages += 1;
    if (emptyPages >= maxEmptyPages) return page;
  }
}

/**
 * Keeps an edited integration draft while allowing a late-loaded settings
 * object to populate untouched fields. Prevents a failed initial fetch from
 * later clearing PITR or Telegram configuration.
 */
export function resolveBackupDraft(current: string, loaded: string, touched: boolean): string {
  return touched ? current : loaded;
}

export function backupFileDownloadPath(filename: string, storageId?: number): string {
  const params = new URLSearchParams();
  if (storageId !== undefined) params.set("storage_id", String(storageId));
  const query = params.toString();
  return `/api/cabinet/admin/backups/files/${encodeURIComponent(filename)}${query ? `?${query}` : ""}`;
}
