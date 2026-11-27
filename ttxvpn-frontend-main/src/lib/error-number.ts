const ERROR_NUMBER_PATTERN = /^E\d{4}$/;

export function normalizeErrorNumber(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return ERROR_NUMBER_PATTERN.test(trimmed) ? trimmed : null;
}

/** Adds the stable backend number to a localized message without replacing it. */
export function messageWithErrorNumber(message: string, value: unknown): string {
  const number = normalizeErrorNumber(value);
  return number ? `${message} (${number})` : message;
}
