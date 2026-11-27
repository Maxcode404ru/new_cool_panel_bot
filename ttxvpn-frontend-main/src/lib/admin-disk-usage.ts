import { formatBytes } from "./format.ts";

export function formatAdminDiskUsage(used: unknown, free: unknown): string | null {
  if (
    typeof used !== "number" || !Number.isFinite(used) || used < 0 ||
    typeof free !== "number" || !Number.isFinite(free) || free < 0
  ) {
    return null;
  }

  return `${formatBytes(used)} / ${formatBytes(free)}`;
}
