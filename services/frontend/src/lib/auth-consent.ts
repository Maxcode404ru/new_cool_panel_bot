// Accept only an explicit true value. Query strings arrive as strings; JSON
// bodies may carry a boolean. Anything else (missing, "false", "1", objects)
// is not consent.
export function hasTermsConsent(value: unknown): boolean {
  return value === true || value === "true";
}
