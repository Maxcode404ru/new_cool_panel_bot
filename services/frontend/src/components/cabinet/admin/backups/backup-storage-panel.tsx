"use client";

import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { Archive, Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { BackupJobsList } from "@/components/cabinet/admin/backups/backup-jobs-list";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import {
  backupFileDownloadPath,
  followBackupFileCursor,
} from "@/lib/admin-backups";
import { buttonVariants } from "@/components/ui/button-variants";
import { formatBytes, formatDateTime } from "@/lib/format";
import type {
  AdminBackupFile,
  AdminBackupFilePage,
  AdminBackupJob,
  AdminBackupSettings,
  AdminBackupStorage,
} from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface BackupStoragePanelProps {
  settings: AdminBackupSettings | null;
  storages: AdminBackupStorage[] | null;
  jobs: AdminBackupJob[] | null;
  onJobsChange: Dispatch<SetStateAction<AdminBackupJob[] | null>>;
  onGoToSettings: () => void;
  t: Translations["admin_backups"];
  lang: Locale;
}

const selectClass = "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";

function errorMessage(code: string | null | undefined, t: Translations["admin_backups"]): string {
  const key = code as keyof Translations["admin_backups"]["errors"];
  return key && key in t.errors ? t.errors[key] : t.errors.generic;
}

function kindLabel(kind: AdminBackupFile["kind"], t: Translations["admin_backups"]): string {
  return kind === "recovery" ? t.storage.kind_recovery : t.storage.kind_logs;
}

export function BackupStoragePanel({
  settings,
  storages,
  jobs,
  onJobsChange,
  onGoToSettings,
  t,
  lang,
}: BackupStoragePanelProps) {
  const [destination, setDestination] = useState(0);
  const [files, setFiles] = useState<AdminBackupFile[] | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [cursorHistory, setCursorHistory] = useState<(string | null)[]>([null]);
  const [pageIndex, setPageIndex] = useState(0);
  const [filesPending, setFilesPending] = useState(false);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [filesNotice, setFilesNotice] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AdminBackupFile | null>(null);
  const [jobPending, setJobPending] = useState(false);
  const [jobNotice, setJobNotice] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);
  const [trackingJobId, setTrackingJobId] = useState<string | null>(null);
  const filesRequest = useRef(0);
  const destinationRef = useRef(destination);

  useEffect(() => {
    destinationRef.current = destination;
  }, [destination]);

  const selectedStorage = destination === 0
    ? null
    : storages?.find((storage) => storage.id === destination) ?? null;
  const passwordMissing = settings ? !settings.password_configured : false;

  useEffect(() => {
    if (destination !== 0 && storages && !storages.some((storage) => storage.id === destination)) {
      setDestination(0);
    }
  }, [destination, storages]);

  async function loadFiles(cursor: string | null) {
    const requestId = ++filesRequest.current;
    setFilesPending(true);
    setFilesError(null);
    try {
      const page = await followBackupFileCursor(async (nextCursorValue) => {
        const params = new URLSearchParams();
        if (destination !== 0) params.set("storage_id", String(destination));
        if (nextCursorValue) params.set("cursor", nextCursorValue);
        const query = params.toString();
        const response = await fetch(`/api/cabinet/admin/backups/files${query ? `?${query}` : ""}`, {
          cache: "no-store",
        });
        const body = await response.json().catch(() => null);
        if (!response.ok) throw new Error(body?.error ?? "request_failed");
        return body as AdminBackupFilePage;
      }, cursor);
      if (requestId !== filesRequest.current) return;
      setFiles(page.items);
      setNextCursor(page.next_cursor);
    } catch (error) {
      if (requestId !== filesRequest.current) return;
      setFilesError(errorMessage(error instanceof Error ? error.message : null, t));
      setFiles(null);
      setNextCursor(null);
    } finally {
      if (requestId === filesRequest.current) setFilesPending(false);
    }
  }

  useEffect(() => {
    filesRequest.current += 1;
    setCursorHistory([null]);
    setPageIndex(0);
    setFiles(null);
    setNextCursor(null);
    setFilesNotice(null);
    void loadFiles(null);
    // A destination switch starts a fresh cursor chain.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [destination]);

  const hasActiveJobs = jobs?.some((job) => job.status === "queued" || job.status === "running") ?? false;

  useEffect(() => {
    if (!hasActiveJobs) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        const response = await fetch("/api/cabinet/admin/backups/jobs", { cache: "no-store" });
        const body = await response.json().catch(() => null);
        if (response.ok && !cancelled) onJobsChange(body as AdminBackupJob[]);
      } catch {
        // Keep the last known job state; the next tick retries.
      }
    }, 5_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [hasActiveJobs, onJobsChange]);

  useEffect(() => {
    if (!trackingJobId) return;
    let cancelled = false;
    async function poll() {
      try {
        const response = await fetch(`/api/cabinet/admin/backups/jobs/${encodeURIComponent(trackingJobId ?? "")}`, {
          cache: "no-store",
        });
        const body = await response.json().catch(() => null);
        if (!response.ok || cancelled) return;
        const job = body as AdminBackupJob;
        onJobsChange((current) => {
          const list = current ?? [];
          return list.some((item) => item.id === job.id)
            ? list.map((item) => item.id === job.id ? job : item)
            : [job, ...list];
        });
        if (job.status === "completed" || job.status === "failed") setTrackingJobId(null);
      } catch {
        // Polling retries while the job remains tracked.
      }
    }
    void poll();
    const timer = setInterval(() => void poll(), 3_000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [trackingJobId, onJobsChange]);

  function goPrevious() {
    if (pageIndex === 0) return;
    const previous = cursorHistory[pageIndex - 1] ?? null;
    setPageIndex(pageIndex - 1);
    void loadFiles(previous);
  }

  function goNext() {
    if (!nextCursor) return;
    const next = nextCursor;
    setCursorHistory((current) => [...current.slice(0, pageIndex + 1), next]);
    setPageIndex(pageIndex + 1);
    void loadFiles(next);
  }

  async function removeFile() {
    if (!deleteTarget) return;
    const target = deleteTarget;
    const targetDestination = destination;
    setDeleteTarget(null);
    setFilesPending(true);
    setFilesNotice(null);
    try {
      const params = new URLSearchParams();
      if (targetDestination !== 0) params.set("storage_id", String(targetDestination));
      const query = params.toString();
      const response = await fetch(
        `/api/cabinet/admin/backups/files/${encodeURIComponent(target.filename)}${query ? `?${query}` : ""}`,
        { method: "DELETE" },
      );
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setFilesError(errorMessage(body?.error, t));
        setFilesPending(false);
        return;
      }
      if (destinationRef.current !== targetDestination) return;
      setFilesNotice(t.storage.deleted);
      if (files && files.length <= 1 && pageIndex > 0) goPrevious();
      else void loadFiles(cursorHistory[pageIndex] ?? null);
    } catch {
      setFilesError(t.errors.unavailable_error);
      setFilesPending(false);
    }
  }

  async function refreshJobs() {
    setJobPending(true);
    setJobError(null);
    try {
      const response = await fetch("/api/cabinet/admin/backups/jobs", { cache: "no-store" });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setJobError(errorMessage(body?.error, t));
        return;
      }
      onJobsChange(body as AdminBackupJob[]);
    } catch {
      setJobError(t.errors.unavailable_error);
    } finally {
      setJobPending(false);
    }
  }

  async function startBackup() {
    setJobPending(true);
    setJobError(null);
    setJobNotice(null);
    try {
      const response = await fetch("/api/cabinet/admin/backups/jobs", { method: "POST" });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setJobError(errorMessage(body?.error, t));
        return;
      }
      const job = body as AdminBackupJob;
      onJobsChange((current) => [job, ...(current ?? [])]);
      setTrackingJobId(job.id);
      setJobNotice(t.storage.backup_started);
    } catch {
      setJobError(t.errors.unavailable_error);
    } finally {
      setJobPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-5 flex items-start gap-3">
          <Archive size={20} className="mt-0.5 shrink-0 text-accent-bright" />
          <div>
            <h2 className="text-base font-semibold">{t.storage.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.storage.description}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <div>
            <label htmlFor="backup-destination" className="mb-1.5 block text-xs text-muted-foreground">
              {t.storage.destination_label}
            </label>
            <select
              id="backup-destination"
              value={String(destination)}
              onChange={(event) => setDestination(Number(event.target.value))}
              disabled={filesPending}
              className={selectClass}
            >
              <option value="0">{t.storage.local_destination}</option>
              {(storages ?? []).map((storage) => (
                <option key={storage.id} value={String(storage.id)}>
                  {storage.name}{storage.enabled ? "" : ` (${t.common.disabled})`}
                </option>
              ))}
            </select>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => void loadFiles(cursorHistory[pageIndex] ?? null)}
            disabled={filesPending}
          >
            {t.storage.refresh_files}
          </Button>
        </div>

        {selectedStorage && (
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span>{selectedStorage.endpoint ?? "—"}</span>
            <span>·</span>
            <span>{selectedStorage.bucket ?? "—"}</span>
            <span>·</span>
            <span>{selectedStorage.prefix}</span>
            <span>·</span>
            <span>{selectedStorage.region}</span>
            <Badge variant={selectedStorage.enabled ? "default" : "accent"}>
              {selectedStorage.enabled ? t.common.enabled : t.common.disabled}
            </Badge>
          </div>
        )}

        <div className="mt-4 space-y-2">
          {filesPending && files === null && <p className="text-sm text-muted-foreground">{t.storage.files_loading}</p>}
          {!filesPending && files?.length === 0 && <p className="text-sm text-muted-foreground">{t.storage.files_empty}</p>}
          {(files ?? []).map((file) => (
            <div key={`${file.kind}-${file.filename}`} className="flex flex-col gap-2 rounded-lg border border-border bg-background/40 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="muted">{kindLabel(file.kind, t)}</Badge>
                  <code className="break-all text-xs">{file.filename}</code>
                </div>
                <div className="mt-1 text-xs text-muted-foreground">
                  {formatBytes(file.size)} · {formatDateTime(file.created_at, lang)}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <Can permission="admin.backups.download">
                  <a
                    href={backupFileDownloadPath(file.filename, destination === 0 ? undefined : destination)}
                    className={buttonVariants({ variant: "secondary", size: "xs" })}
                    download
                  >
                    {t.storage.download}
                  </a>
                </Can>
                <Can permission="admin.backups.delete">
                  <Button type="button" variant="ghost" size="xs" className="hover:text-accent-bright" onClick={() => setDeleteTarget(file)} disabled={filesPending}>
                    {t.common.delete}
                  </Button>
                </Can>
              </div>
            </div>
          ))}
          {filesError && <p className="text-sm text-accent-bright">{filesError}</p>}
          {filesNotice && <p className="text-xs text-green-500">{filesNotice}</p>}
        </div>

        {(pageIndex > 0 || nextCursor) && (
          <div className="mt-4 flex items-center justify-center gap-3 text-sm">
            {pageIndex > 0 ? (
              <button type="button" onClick={goPrevious} disabled={filesPending} className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground disabled:opacity-40">
                {t.storage.prev_page}
              </button>
            ) : (
              <span className="text-muted-foreground/40">{t.storage.prev_page}</span>
            )}
            <span className="text-muted-foreground">{t.storage.page_label} {pageIndex + 1}</span>
            {nextCursor ? (
              <button type="button" onClick={goNext} disabled={filesPending} className="flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground disabled:opacity-40">
                {t.storage.next_page}
              </button>
            ) : (
              <span className="text-muted-foreground/40">{t.storage.next_page}</span>
            )}
          </div>
        )}
      </Card>

      <Card>
        <div className="mb-4">
          <h2 className="text-base font-semibold">{t.storage.backup_heading}</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.storage.backup_description}</p>
        </div>
        {passwordMissing && (
          <div className="mb-4 rounded-lg border border-amber-500/30 bg-background/40 p-3">
            <p className="text-xs text-amber-500">{t.storage.password_required}</p>
            <Button type="button" variant="secondary" size="xs" className="mt-2" onClick={onGoToSettings}>
              {t.storage.go_to_settings}
            </Button>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Can permission="admin.backups.run">
            <Button type="button" onClick={() => void startBackup()} disabled={jobPending || passwordMissing}>
              {jobPending ? t.storage.backup_starting : t.storage.backup_button}
            </Button>
          </Can>
          {jobNotice && (
            <span className="inline-flex items-center gap-1 text-xs text-green-500">
              <Check size={14} />{jobNotice}
            </span>
          )}
        </div>
        {jobError && <p className="mt-3 text-sm text-accent-bright">{jobError}</p>}
      </Card>

      <BackupJobsList
        jobs={jobs}
        storages={storages}
        pending={jobPending}
        onRefresh={() => void refreshJobs()}
        t={t}
        lang={lang}
      />

      {deleteTarget && (
        <ConfirmModal
          heading={t.storage.delete_heading}
          description={t.storage.delete_description.replace("{filename}", deleteTarget.filename)}
          confirmLabel={t.common.delete}
          cancelLabel={t.common.cancel}
          onConfirm={() => void removeFile()}
          onCancel={() => setDeleteTarget(null)}
        />
      )}
    </div>
  );
}
