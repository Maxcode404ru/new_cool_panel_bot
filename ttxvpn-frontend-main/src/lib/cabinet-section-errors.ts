export function isTemporaryCabinetDependencyError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;

  const candidate = error as { name?: unknown; status?: unknown; detail?: unknown };
  if (candidate.name === "BackendUnreachableError") return true;

  return candidate.status === 502
    || candidate.status === 504
    || (candidate.status === 503 && candidate.detail === "Remnawave unavailable");
}
