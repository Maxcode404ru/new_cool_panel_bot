import {
  EXTERNAL_AUTH_PROVIDERS,
  PROFILE_EXISTS_SUPPORT_REQUIRED_CODES,
  type ExternalAuthProvider,
} from "./provider-constants.ts";

export function profileExistsSupportRequiredProvider(detail: unknown): ExternalAuthProvider | null {
  if (typeof detail !== "string") return null;

  for (const provider of EXTERNAL_AUTH_PROVIDERS) {
    if (PROFILE_EXISTS_SUPPORT_REQUIRED_CODES[provider] === detail) return provider;
  }

  return null;
}
