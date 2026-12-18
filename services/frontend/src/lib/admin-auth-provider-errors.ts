const ADMIN_AUTH_PROVIDER_ERROR_MESSAGES = {
  "configuration_error: auth_provider_encryption_key_missing": "configuration_error_encryption_key_missing",
  "configuration_error: auth_provider_encryption_key_invalid": "configuration_error_encryption_key_invalid",
} as const;

export type AdminAuthProviderErrorMessageKey = typeof ADMIN_AUTH_PROVIDER_ERROR_MESSAGES[keyof typeof ADMIN_AUTH_PROVIDER_ERROR_MESSAGES];

export interface AdminAuthProviderErrorMessages {
  update_error: string;
  configuration_error_encryption_key_missing: string;
  configuration_error_encryption_key_invalid: string;
}

export function resolveAdminAuthProviderUpdateError(
  error: string,
  messages: AdminAuthProviderErrorMessages,
): string {
  const messageKey = ADMIN_AUTH_PROVIDER_ERROR_MESSAGES[error as keyof typeof ADMIN_AUTH_PROVIDER_ERROR_MESSAGES];
  return messageKey ? messages[messageKey] : messages.update_error;
}
