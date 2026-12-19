export function addTouchedWriteOnlyField(
  payload: Record<string, unknown>,
  field: string,
  value: string,
  touched: boolean,
): void {
  if (touched) payload[field] = value;
}

const WRITE_ONLY_KEYS = new Set([
  "technical_bot_token",
  "access_key",
  "secret_key",
  "backup_password",
  "github_api_token",
  "merchant_id",
  "api_key",
  "public_key",
  "webhook_secret",
  "cash_key",
  "client_secret",
]);

export function stripWriteOnlyFields(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stripWriteOnlyFields);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.entries(value)
      .filter(([key]) => !WRITE_ONLY_KEYS.has(key))
      .map(([key, nested]) => [key, stripWriteOnlyFields(nested)]),
  );
}
