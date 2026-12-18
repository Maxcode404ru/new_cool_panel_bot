const POSITIVE_INTEGER_PATTERN = /^[1-9]\d*$/;
const MAX_SAFE_BACKEND_ID = 2_147_483_647;

/** Strict positive integer path/query ID parser; rejects dotted and zero-padded IDs. */
export function parsePositiveIntegerId(value: string | null | undefined): number | null {
  if (typeof value !== "string" || !POSITIVE_INTEGER_PATTERN.test(value)) return null;
  const id = Number(value);
  return Number.isSafeInteger(id) && id > 0 && id <= MAX_SAFE_BACKEND_ID ? id : null;
}
