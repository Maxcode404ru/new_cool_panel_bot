export interface AdminSettingsErrorMessages {
  fallback: string;
  validation: string;
  notFound: string;
  conflict: string;
  unavailable: string;
  details?: Record<string, string>;
}

const SAFE_ADMIN_ERROR_DETAILS = new Set([
  "invalid_s3_url",
  "invalid_remnawave_url",
  "remnawave_api_key_required",
  "invalid_payment_webhook_path",
  "invalid_payment_description_template",
  "unknown_payment_description_placeholder",
  "duplicate_payment_webhook_path",
  "webhook_not_supported_for_stars",
  "rate_only_for_stars",
  "invalid_payment_webhook_base_url",
  "webhook_base_url_cannot_be_null",
  "check_interval_minutes_cannot_be_null",
  "check_max_hours_cannot_be_null",
  "check_cooldown_seconds_cannot_be_null",
  "recreate_cooldown_seconds_cannot_be_null",
  "balance_topup_max_amount_cannot_be_null",
  "cashback_percent_cannot_be_null",
  "bonus_min_topup_cannot_be_null",
  "referrer_bonus_cannot_be_null",
  "referred_bonus_cannot_be_null",
  "unknown_payment_provider",
  "moxin_fields_only",
  "moxin_uses_shop_id",
  "invalid_moxin_secret",
  "invalid_moxin_webhook_secret",
  "invalid_moxin_cash_key",
  "invalid_payment_provider_secret",
  "invalid_cispay_api_key",
  "invalid_anore_api_key",
  "invalid_anore_webhook_secret",
  "anore_uses_shop_id",
  "invalid_rollypay_api_key",
  "invalid_rollypay_webhook_secret",
  "rollypay_uses_api_key",
  "invalid_payment_provider_field",
  "anore_not_configured",
  "anore_configuration_error",
  "invalid_payment_timeout",
  "subscription_page_not_found",
  "unknown_settings_section",
  "unsupported_update_service",
  "duplicate_update_service",
  "invalid_timezone",
  "invalid_brand_name",
  "invalid_logo_url",
  "unsupported_logo_image",
  "logo_file_too_large",
  "logo_source_unavailable",
  "invalid_brand_theme",
  "invalid_brand_background",
  "invalid_brand_accent",
  "custom_font_missing",
  "font_file_too_large",
  "unsupported_font_format",
  "ends_at_timezone_required",
  "unknown_provider",
  "provider_credentials_invalid",
  "provider_unavailable",
  "invalid_payment_method_provider",
  "invalid_payment_method_key",
  "invalid_payment_method_amount",
  "invalid_payment_method_markup",
  "invalid_stars_rate",
  "duplicate_payment_method",
  "payment_method_not_found",
  "invalid_payment_method_order",
  "stale_payment_method_order",
  "configuration_error: auth_provider_encryption_key_missing",
  "configuration_error: auth_provider_encryption_key_invalid",
  "Remnawave unavailable",
]);

export function safeAdminErrorDetail(detail: unknown): string | undefined {
  return typeof detail === "string" && SAFE_ADMIN_ERROR_DETAILS.has(detail) ? detail : undefined;
}

export function resolveAdminSettingsError(
  status: number,
  detail: unknown,
  messages: AdminSettingsErrorMessages,
): string {
  if (typeof detail === "string" && messages.details?.[detail]) {
    return messages.details[detail];
  }
  if (status === 422) return messages.validation;
  if (status === 404) return messages.notFound;
  if (status === 409) return messages.conflict;
  if (status === 502 || status === 503) return messages.unavailable;
  return messages.fallback;
}
