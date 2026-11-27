const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isCisPayMerchantIdInput(value: string): boolean {
  const normalized = value.trim();
  return normalized === "" || UUID_PATTERN.test(normalized);
}

export function isCisPayApiKeyInput(value: string): boolean {
  return value === "" || (value.length <= 4096 && value.startsWith("cis_sec_") && /^[\x00-\x7F]*$/.test(value) && !/\s/.test(value));
}
