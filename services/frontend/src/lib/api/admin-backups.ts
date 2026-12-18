import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";

export interface AdminBackupSettings {
  database_time: string;
  local_retention_days: number;
  compression_level: number;
  telegram_notify: boolean;
  telegram_send_file: boolean;
  telegram_target: string | null;
  pitr_storage_id: number | null;
  password_configured: boolean;
}

export interface AdminBackupSettingsUpdate {
  database_time?: string;
  local_retention_days?: number;
  compression_level?: number;
  telegram_notify?: boolean;
  telegram_send_file?: boolean;
  telegram_target?: string | null;
  pitr_storage_id?: number | null;
  password?: string;
}

export interface AdminBackupStorage {
  id: number;
  name: string;
  endpoint: string | null;
  bucket: string | null;
  prefix: string;
  region: string;
  enabled: boolean;
  retention_days: number;
  access_configured: boolean;
  secret_configured: boolean;
  created_at: string;
}

export interface AdminBackupStorageInput {
  name: string;
  endpoint: string | null;
  bucket: string;
  prefix: string;
  region: string;
  enabled: boolean;
  retention_days: number;
  access_key?: string;
  secret_key?: string;
}

export type AdminBackupStorageUpdate = Partial<AdminBackupStorageInput>;

export interface AdminBackupStorageConnection {
  readable: boolean;
}

export type AdminBackupJobKind = "recovery" | "logs";
export type AdminBackupJobStatus = "queued" | "running" | "completed" | "failed";

export interface AdminBackupDeliveryResults {
  local?: boolean;
  s3?: Record<string, boolean>;
  telegram?: Record<string, boolean>;
  external_blocked?: string;
  local_retention?: boolean;
}

export interface AdminBackupJob {
  id: string;
  kind: AdminBackupJobKind;
  status: AdminBackupJobStatus;
  attempt_count: number;
  filename: string | null;
  error_code: string | null;
  delivery_results: AdminBackupDeliveryResults | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface AdminBackupFile {
  filename: string;
  kind: "recovery" | "logs";
  size: number;
  created_at: string;
}

export interface AdminBackupFilePage {
  items: AdminBackupFile[];
  next_cursor: string | null;
}

interface BackendRequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
}

async function adminBackupRequest<T>(
  token: string,
  path: string,
  options: BackendRequestOptions = {},
): Promise<T> {
  const res = await backendFetch(`/admin/backups${path}`, {
    method: options.method ?? "GET",
    token,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (!res.ok) {
    throw new BackendError(res.status, `Admin backup request failed: ${path}`, await readErrorDetailUnknown(res));
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function fetchAdminBackupSettings(token: string): Promise<AdminBackupSettings> {
  return adminBackupRequest<AdminBackupSettings>(token, "/settings");
}

export function updateAdminBackupSettings(
  token: string,
  input: AdminBackupSettingsUpdate,
): Promise<AdminBackupSettings> {
  return adminBackupRequest<AdminBackupSettings>(token, "/settings", { method: "PATCH", body: input });
}

export function fetchAdminBackupStorages(token: string): Promise<AdminBackupStorage[]> {
  return adminBackupRequest<AdminBackupStorage[]>(token, "/storages");
}

export function createAdminBackupStorage(
  token: string,
  input: AdminBackupStorageInput,
): Promise<AdminBackupStorage> {
  return adminBackupRequest<AdminBackupStorage>(token, "/storages", { method: "POST", body: input });
}

export function updateAdminBackupStorage(
  token: string,
  storageId: number,
  input: AdminBackupStorageUpdate,
): Promise<AdminBackupStorage> {
  return adminBackupRequest<AdminBackupStorage>(token, `/storages/${storageId}`, { method: "PATCH", body: input });
}

export function deleteAdminBackupStorage(token: string, storageId: number): Promise<void> {
  return adminBackupRequest<void>(token, `/storages/${storageId}`, { method: "DELETE" });
}

export function testAdminBackupStorage(
  token: string,
  storageId: number,
): Promise<AdminBackupStorageConnection> {
  return adminBackupRequest<AdminBackupStorageConnection>(token, `/storages/${storageId}/test`, { method: "POST" });
}

export function fetchAdminBackupJobs(token: string): Promise<AdminBackupJob[]> {
  return adminBackupRequest<AdminBackupJob[]>(token, "/jobs");
}

export function createAdminBackupJob(token: string): Promise<AdminBackupJob> {
  return adminBackupRequest<AdminBackupJob>(token, "/jobs", { method: "POST" });
}

export function fetchAdminBackupJob(token: string, jobId: string): Promise<AdminBackupJob> {
  return adminBackupRequest<AdminBackupJob>(token, `/jobs/${encodeURIComponent(jobId)}`);
}

export function fetchAdminBackupFiles(
  token: string,
  input: { storageId?: number; cursor?: string | null } = {},
): Promise<AdminBackupFilePage> {
  const params = new URLSearchParams();
  if (input.storageId !== undefined) params.set("storage_id", String(input.storageId));
  if (input.cursor) params.set("cursor", input.cursor);
  const query = params.toString();
  return adminBackupRequest<AdminBackupFilePage>(token, `/files${query ? `?${query}` : ""}`);
}

export function deleteAdminBackupFile(
  token: string,
  filename: string,
  storageId?: number,
): Promise<void> {
  const params = new URLSearchParams();
  if (storageId !== undefined) params.set("storage_id", String(storageId));
  const query = params.toString();
  return adminBackupRequest<void>(
    token,
    `/files/${encodeURIComponent(filename)}${query ? `?${query}` : ""}`,
    { method: "DELETE" },
  );
}
