/**
 * The backend never sends a stored Remnawave API key to a new address: a
 * change to a different non-empty URL must carry `api_key` in the same PATCH,
 * otherwise it answers `422 remnawave_api_key_required`.
 */
export function remnawaveApiKeyRequired(savedUrl: string | null, nextUrl: string, apiKeyConfigured: boolean): boolean {
  const next = nextUrl.trim();
  return apiKeyConfigured && next !== "" && next !== (savedUrl ?? "").trim();
}
