/** Preserve the issued key verbatim. Empty input clears it. */
export function isRollyPayApiKeyInput(value: string): boolean {
  return value === "" || /^[!-~]{5,4096}$/.test(value);
}

/** The webhook signing secret is opaque ASCII without whitespace; an empty value clears it. */
export function isRollyPayWebhookSecretInput(value: string): boolean {
  return value === "" || (value.length <= 4096 && /^[\x00-\x7F]*$/.test(value) && value.trim() !== "" && !/\s/.test(value));
}
