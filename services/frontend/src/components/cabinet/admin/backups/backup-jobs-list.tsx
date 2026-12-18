"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import type { AdminBackupJob, AdminBackupStorage } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface BackupJobsListProps {
  jobs: AdminBackupJob[] | null;
  storages: AdminBackupStorage[] | null;
  pending: boolean;
  onRefresh: () => void;
  t: Translations["admin_backups"];
  lang: Locale;
}

function errorText(code: string | null, t: Translations["admin_backups"]): string {
  if (!code) return "";
  const key = code as keyof Translations["admin_backups"]["errors"];
  return key in t.errors ? t.errors[key] : t.storage.error_unknown;
}

function statusClass(status: AdminBackupJob["status"]): string {
  if (status === "completed") return "text-green-500 border-green-500/30 bg-green-500/10";
  if (status === "failed") return "text-accent-bright border-accent-bright/30 bg-accent-bright/10";
  return "text-amber-500 border-amber-500/30 bg-amber-500/10";
}

function statusLabel(status: AdminBackupJob["status"], t: Translations["admin_backups"]): string {
  return t.storage[`status_${status}` as keyof Translations["admin_backups"]["storage"]] as string;
}

function jobKindLabel(kind: AdminBackupJob["kind"], t: Translations["admin_backups"]): string {
  return kind === "recovery" ? t.storage.job_recovery : t.storage.job_logs;
}

function DeliveryResults({
  job,
  storages,
  t,
}: {
  job: AdminBackupJob;
  storages: AdminBackupStorage[] | null;
  t: Translations["admin_backups"];
}) {
  const results = job.delivery_results;
  if (!results) return null;
  const deliveries: { key: string; label: string; ok: boolean }[] = [];

  if (results.local !== undefined) {
    deliveries.push({ key: "local", label: t.storage.delivery_local, ok: results.local });
  }
  for (const [storageId, ok] of Object.entries(results.s3 ?? {})) {
    const name = storages?.find((storage) => String(storage.id) === storageId)?.name ?? `S3 #${storageId}`;
    deliveries.push({ key: `s3-${storageId}`, label: `${t.storage.delivery_s3} · ${name}`, ok });
  }
  for (const [target, ok] of Object.entries(results.telegram ?? {})) {
    const label = target === "owner" ? t.storage.delivery_owner : t.storage.delivery_chat;
    deliveries.push({ key: `telegram-${target}`, label: `${t.storage.delivery_telegram} · ${label}`, ok });
  }

  return (
    <div className="mt-2 space-y-1.5">
      {deliveries.length > 0 && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {deliveries.map((delivery) => (
            <span key={delivery.key} className="inline-flex items-center gap-1.5">
              <span className={`h-1.5 w-1.5 rounded-full ${delivery.ok ? "bg-green-500" : "bg-accent-bright"}`} />
              {delivery.label}: {delivery.ok ? t.storage.delivery_ok : t.storage.delivery_failed}
            </span>
          ))}
        </div>
      )}
      {results.external_blocked === "backup_password_required" && (
        <p className="text-xs text-amber-500">{t.storage.delivery_blocked_password}</p>
      )}
      {deliveries.length === 0 && !results.external_blocked && (
        <p className="text-xs text-muted-foreground">{t.storage.delivery_none}</p>
      )}
    </div>
  );
}

export function BackupJobsList({ jobs, storages, pending, onRefresh, t, lang }: BackupJobsListProps) {
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">{t.storage.jobs_heading}</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.storage.jobs_description}</p>
        </div>
        <Button type="button" variant="secondary" size="sm" onClick={onRefresh} disabled={pending}>
          {t.common.refresh}
        </Button>
      </div>

      {!jobs ? (
        <p className="text-sm text-muted-foreground">{t.storage.jobs_unavailable}</p>
      ) : jobs.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t.storage.jobs_empty}</p>
      ) : (
        <div className="space-y-2">
          {jobs.map((job) => (
            <div key={job.id} className="rounded-lg border border-border bg-background/40 px-3 py-2.5 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{jobKindLabel(job.kind, t)}</span>
                    <Badge variant="muted" className={statusClass(job.status)}>
                      {statusLabel(job.status, t)}
                    </Badge>
                    {job.attempt_count > 1 && (
                      <span className="text-xs text-muted-foreground">
                        {t.storage.attempts}: {job.attempt_count}
                      </span>
                    )}
                  </div>
                  {job.filename && <code className="mt-1 block break-all text-xs text-muted-foreground">{job.filename}</code>}
                  <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    <span>{t.storage.job_created}: {formatDateTime(job.created_at, lang)}</span>
                    {job.completed_at && <span>{t.storage.job_completed}: {formatDateTime(job.completed_at, lang)}</span>}
                  </div>
                  <DeliveryResults job={job} storages={storages} t={t} />
                  {job.error_code && <p className="mt-2 text-xs text-accent-bright">{errorText(job.error_code, t)}</p>}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
