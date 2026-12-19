const SAFE_BACKUP_ERRORS = new Set([
  "backup_settings_unavailable",
  "backup_storage_name_exists",
  "backup_storage_location_exists",
  "backup_storage_not_found",
  "backup_storage_incomplete",
  "backup_storage_connection_failed",
  "backup_storage_request_failed",
  "pitr_switch_requires_operator",
  "pitr_storage_in_use",
  "backup_password_required",
  "backup_job_not_found",
  "backup_file_not_found",
  "invalid_cursor",
  "invalid_backup_time",
  "invalid_telegram_target",
  "invalid_archive_password",
  "invalid_s3_url",
  "invalid_s3_prefix",
  "required_field_cannot_be_null",
]);

const FIELD_ERRORS: Record<string, string> = {
  database_time: "invalid_backup_time",
  local_retention_days: "invalid_backup_retention",
  compression_level: "invalid_backup_compression",
  telegram_target: "invalid_telegram_target",
  password: "invalid_archive_password",
  name: "invalid_storage_name",
  bucket: "invalid_storage_bucket",
  region: "invalid_storage_region",
  endpoint: "invalid_s3_url",
  prefix: "invalid_s3_prefix",
  retention_days: "invalid_backup_retention",
  pitr_storage_id: "invalid_pitr_target",
  access_key: "invalid_storage_credentials",
  secret_key: "invalid_storage_credentials",
};

/**
 * Maps the backend backup contract to a fixed frontend error vocabulary.
 * Unknown backend details are never forwarded to the browser.
 */
export function backupErrorCode(status: number, detail: unknown): string {
  if (typeof detail === "string" && SAFE_BACKUP_ERRORS.has(detail)) return detail;
  if (Array.isArray(detail)) {
    const field = detail[0]?.loc?.at?.(-1);
    if (typeof field === "string" && FIELD_ERRORS[field]) return FIELD_ERRORS[field];
  }
  if (status === 422) return "validation_error";
  if (status === 404) return "not_found_error";
  if (status === 409) return "conflict_error";
  if (status === 502 || status === 503) return "unavailable_error";
  return "request_failed";
}
