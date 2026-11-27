import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";
import {
  MIGRATION_PROVIDER_CATEGORIES,
  type MigrationProviderCategory,
} from "@/lib/migration-constants";

export { MIGRATION_PROVIDER_CATEGORIES, type MigrationProviderCategory };

export type MigrationSessionStatus =
  | "analyzing"
  | "ready"
  | "running"
  | "stop_requested"
  | "stopped"
  | "reconciling"
  | "completed"
  | "completed_with_errors"
  | "failed";

export type MigrationSessionStage =
  | "upload"
  | "analyze"
  | "configure"
  | "execute_users"
  | "execute_referrals"
  | "reconcile"
  | "done";

export type MigrationUserScope = "ALL" | "ACTIVE_ONLY" | "EVER_SUBSCRIBED";

export type MigrationExistingUserAction = "create" | "sync" | "skip";

export type ProviderCounts = Record<MigrationProviderCategory, number>;

export interface MigrationTariffMappingEntry {
  plan_id: number;
  period_id?: number | null;
}

export interface MigrationConflictResolution {
  code: string;
  action: string;
}

export type MigrationConflictActionName = "skip" | "sync_except_device_limit" | "select_target";

export interface MigrationItemConflictResolution {
  code: string;
  action: MigrationConflictActionName;
  user_id?: number | null;
}

export interface MigrationConflictResolutionInput {
  code: string;
  action: MigrationConflictActionName;
  user_id?: number;
}

export interface MigrationConfig {
  tariff_mapping?: Record<string, MigrationTariffMappingEntry> | null;
  user_scope?: MigrationUserScope | null;
  provider_filter?: Partial<Record<MigrationProviderCategory, boolean>> | null;
  existing_user_default_action?: MigrationExistingUserAction | null;
  existing_user_overrides?: Record<string, MigrationExistingUserAction> | null;
  conflict_resolutions?: Record<string, MigrationConflictResolution> | null;
}

export interface MigrationAnalysisSnapshot {
  total_users: number;
  total_subscriptions: number;
  total_tariffs: number;
  raw_subscription_status_counts: Record<string, number>;
  source_user_status_counts: Record<string, number>;
  effective_active_count: number;
  effective_expired_count: number;
  active_status_but_already_past_end_date: number;
  canonical_subscription_missing_end_date_count: number;
  null_tariff_count: number;
  autopay_enabled_count: number;
  provider_counts: ProviderCounts;
  no_telegram_id_count: number;
  referred_by_set_count: number;
  tariffs: MigrationTariffSource[];
  duplicate_of_session_id: number | null;
}

export interface MigrationSelectionPreview {
  selected: number;
  active: number;
  expired: number;
  never_subscribed: number;
  existing_users: number;
  new_users: number;
  provider_counts: ProviderCounts;
  source_status_counts: Record<string, number>;
}

export interface MigrationSessionOut {
  id: number;
  status: MigrationSessionStatus;
  stage: MigrationSessionStage;
  file_sha256: string;
  config: MigrationConfig;
  analysis_snapshot: MigrationAnalysisSnapshot;
  selection_preview: MigrationSelectionPreview;
  total_selected: number;
  processed: number;
  successful: number;
  merged: number;
  skipped: number;
  conflicts: number;
  failed: number;
  created_at: string;
}

export interface MigrationTariffSource {
  id: number;
  name: string;
  is_active: boolean;
  device_limit: number | null;
  traffic_limit_gb: number | null;
  period_prices: Record<string, number>;
}

export type MigrationItemStatus =
  | "pending"
  | "running"
  | "successful"
  | "merged"
  | "skipped"
  | "excluded"
  | "conflict"
  | "failed";

export interface MigrationItemOut {
  id: number;
  source_user_id: number;
  source_subscription_id: number | null;
  target_user_id: number | null;
  status: MigrationItemStatus;
  existing_user_action: MigrationExistingUserAction | null;
  error_code: string | null;
  warning_codes: string[];
  user_status: string | null;
  effective_active: boolean | null;
  allowed_conflict_actions: MigrationConflictActionName[];
  // Only the internal numeric User.id candidates actually detected during
  // analysis (never arbitrary) — the only ids `select_target` accepts. No PII.
  conflicting_target_user_ids: number[] | null;
  // The resolution actually applied, if any — durable, survives reload.
  conflict_resolution: MigrationItemConflictResolution | null;
}

export interface MigrationUploadResponse {
  session_id: number;
  duplicate_of_session_id: number | null;
}

export interface MigrationValidateResponse {
  ready: boolean;
  blocking_reasons: string[];
}

export interface MigrationReconciliationFailure {
  item_id: number;
  reason: string;
}

export interface MigrationReport {
  status: string;
  total_selected: number;
  processed: number;
  successful: number;
  merged: number;
  skipped: number;
  conflicts: number;
  failed: number;
  reconciliation_failures: MigrationReconciliationFailure[];
  completed_at: string | null;
}

export interface MigrationValidationFailedDetail {
  code: "validation_failed";
  reasons: string[];
}

export function isValidationFailedDetail(detail: unknown): detail is MigrationValidationFailedDetail {
  return (
    typeof detail === "object" &&
    detail !== null &&
    (detail as { code?: unknown }).code === "validation_failed"
  );
}

const BASE = "/admin/migrations/bedolaga";
// Matches the backend nginx `proxy_read_timeout` for this upload: the bound
// covers the transfer of a backup up to 110 MB and its parsing.
const BACKUP_UPLOAD_TIMEOUT_MS = 300_000;

// POST /admin/migrations/bedolaga/upload (AdminAuth, multipart/form-data)
export async function uploadMigrationBackup(token: string, file: File): Promise<MigrationUploadResponse> {
  const form = new FormData();
  form.append("file", file);
  const res = await backendFetch(`${BASE}/upload`, {
    method: "POST",
    token,
    body: form,
    timeoutMs: BACKUP_UPLOAD_TIMEOUT_MS,
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to upload migration backup", detail);
  }
  return res.json();
}

// GET /admin/migrations/bedolaga/{id}
export async function fetchMigrationSession(token: string, id: number): Promise<MigrationSessionOut> {
  const res = await backendFetch(`${BASE}/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch migration session");
  }
  return res.json();
}

// GET /admin/migrations/bedolaga/{id}/tariffs
export async function fetchMigrationTariffs(token: string, id: number): Promise<MigrationTariffSource[]> {
  const res = await backendFetch(`${BASE}/${id}/tariffs`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch migration source tariffs");
  }
  return res.json();
}

// GET /admin/migrations/bedolaga/{id}/items
export async function fetchMigrationItems(
  token: string,
  id: number,
  opts: { statusFilter?: MigrationItemStatus; limit?: number; offset?: number } = {}
): Promise<MigrationItemOut[]> {
  const params = new URLSearchParams();
  if (opts.statusFilter) params.set("status_filter", opts.statusFilter);
  params.set("limit", String(opts.limit ?? 100));
  params.set("offset", String(opts.offset ?? 0));
  const res = await backendFetch(`${BASE}/${id}/items?${params.toString()}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch migration items");
  }
  return res.json();
}

// PATCH /admin/migrations/bedolaga/{id}/config
export async function updateMigrationConfig(
  token: string,
  id: number,
  config: MigrationConfig
): Promise<MigrationSessionOut> {
  const res = await backendFetch(`${BASE}/${id}/config`, {
    method: "PATCH",
    token,
    body: JSON.stringify(config),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to update migration config", detail);
  }
  return res.json();
}

// POST /admin/migrations/bedolaga/{id}/validate
export async function validateMigration(token: string, id: number): Promise<MigrationValidateResponse> {
  const res = await backendFetch(`${BASE}/${id}/validate`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to validate migration");
  }
  return res.json();
}

// POST /admin/migrations/bedolaga/{id}/start
export async function startMigration(token: string, id: number): Promise<MigrationSessionOut> {
  const res = await backendFetch(`${BASE}/${id}/start`, { method: "POST", token });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to start migration", detail);
  }
  return res.json();
}

// POST /admin/migrations/bedolaga/{id}/stop
export async function stopMigration(token: string, id: number): Promise<MigrationSessionOut> {
  const res = await backendFetch(`${BASE}/${id}/stop`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to stop migration");
  }
  return res.json();
}

// POST /admin/migrations/bedolaga/{id}/resume
export async function resumeMigration(token: string, id: number): Promise<MigrationSessionOut> {
  const res = await backendFetch(`${BASE}/${id}/resume`, { method: "POST", token });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to resume migration", detail);
  }
  return res.json();
}

// POST /admin/migrations/bedolaga/{id}/items/{itemId}/retry
export async function retryMigrationItem(
  token: string,
  id: number,
  itemId: number
): Promise<MigrationItemOut> {
  const res = await backendFetch(`${BASE}/${id}/items/${itemId}/retry`, { method: "POST", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to retry migration item");
  }
  return res.json();
}

export async function resolveMigrationConflictItem(
  token: string,
  id: number,
  itemId: number,
  resolution: MigrationConflictResolutionInput
): Promise<MigrationItemOut> {
  const res = await backendFetch(`${BASE}/${id}/items/${itemId}`, {
    method: "PATCH",
    token,
    body: JSON.stringify({ conflict_resolution: resolution }),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to resolve migration conflict item", detail);
  }
  return res.json();
}

// GET /admin/migrations/bedolaga/{id}/report
export async function fetchMigrationReport(token: string, id: number): Promise<MigrationReport> {
  const res = await backendFetch(`${BASE}/${id}/report`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch migration report");
  }
  return res.json();
}
