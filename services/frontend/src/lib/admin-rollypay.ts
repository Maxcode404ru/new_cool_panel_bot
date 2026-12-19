export const ROLLYPAY_API_KEY_PREFIX = "rpk_";

/** RollyPay API keys use the `rpk_` prefix; an empty value clears the stored key. */
export function isRollyPayApiKeyInput(value: string): boolean {
  return value === "" || (
    value.length <= 4096 &&
    value.startsWith(ROLLYPAY_API_KEY_PREFIX) &&
    value.length > ROLLYPAY_API_KEY_PREFIX.length &&
    /^[\x00-\x7F]*$/.test(value) &&
    !/\s/.test(value)
  );
}

/** The webhook signing secret is opaque ASCII without whitespace; an empty value clears it. */
export function isRollyPayWebhookSecretInput(value: string): boolean {
  return value === "" || (value.length <= 4096 && /^[\x00-\x7F]*$/.test(value) && value.trim() !== "" && !/\s/.test(value));
}
