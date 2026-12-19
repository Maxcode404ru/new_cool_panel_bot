"use client";

import { useEffect, useState } from "react";
import { migrationReasonLabel } from "@/lib/migration-labels";
import { formatDateTime } from "@/lib/format";
import { ConflictsPanel } from "@/components/cabinet/admin/migration/conflicts-panel";
import type { Translations, Locale } from "@/lib/i18n";
import type { MigrationReport, MigrationSessionOut } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface ReportStepProps {
  session: MigrationSessionOut;
  t: Translations["admin_migration"];
  lang: Locale;
  onReset: () => void;
  onSessionUpdate: (session: MigrationSessionOut) => void;
}

export function ReportStep({ session, t, lang, onReset, onSessionUpdate }: ReportStepProps) {
  const [report, setReport] = useState<MigrationReport | null>(null);
  const [loading, setLoading] = useState(session.status !== "failed");
  const [resuming, setResuming] = useState(false);
  const [resumeError, setResumeError] = useState<string | null>(null);

  useEffect(() => {
    if (session.status === "failed") {
      setLoading(false);
      return;
    }
    let cancelled = false;
    fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/report`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled) {
          setReport(data);
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [session.id, session.status]);

  if (session.status === "failed") {
    return (
      <div className="bg-muted/90 border border-accent/30 rounded-xl p-8 text-center max-w-lg mx-auto">
        <h2 className="text-base font-semibold text-accent-bright mb-2">{t.report_failed_heading}</h2>
        <p className="text-sm text-muted-foreground mb-6">{t.report_failed_description}</p>
        <ResetButton t={t} onReset={onReset} />
      </div>
    );
  }

  if (loading || !report) {
    return <p className="text-sm text-muted-foreground">{t.loading}</p>;
  }

  const isPartial = report.status === "completed_with_errors";

  async function handleResume() {
    setResuming(true);
    setResumeError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/resume`, { method: "POST" });
      const data = await res.json();
      if (res.ok) {
        onSessionUpdate(data);
        return;
      }
      setResumeError(
        data.error === "nothing_to_resume" ? t.resume_error_nothing_to_resume : t.resume_error_generic
      );
    } catch {
      setResumeError(t.resume_error_generic);
    } finally {
      setResuming(false);
    }
  }

  return (
    <div className="space-y-6">
      <div
        className={`bg-muted/90 border rounded-xl p-6 ${
          isPartial ? "border-amber-500/30" : "border-green-500/30"
        }`}
      >
        <h2 className={`text-base font-semibold mb-1 ${isPartial ? "text-amber-500" : "text-green-500"}`}>
          {isPartial ? t.report_partial_heading : t.report_success_heading}
        </h2>
        {report.completed_at && (
          <p className="text-xs text-muted-foreground mb-4">
            {t.report_completed_at_prefix} {formatDateTime(report.completed_at, lang)}
          </p>
        )}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-sm">
          <ReportStat label={t.stat_successful} value={report.successful} />
          <ReportStat label={t.stat_merged} value={report.merged} />
          <ReportStat label={t.stat_skipped} value={report.skipped} />
          <ReportStat label={t.stat_conflicts} value={report.conflicts} />
          <ReportStat label={t.stat_failed} value={report.failed} />
        </div>
      </div>

      {report.reconciliation_failures.length > 0 && (
        <div className="bg-muted/90 border border-amber-500/30 rounded-xl p-5">
          <h3 className="text-sm font-semibold text-amber-500 mb-3">
            {t.reconciliation_failures_heading.replace("{count}", String(report.reconciliation_failures.length))}
          </h3>
          <div className="space-y-1.5 max-h-72 overflow-y-auto">
            {report.reconciliation_failures.map((failure) => (
              <div
                key={`${failure.item_id}-${failure.reason}`}
                className="flex items-center justify-between gap-3 rounded-lg border border-border bg-background/40 px-3 py-2 text-xs"
              >
                <span>
                  {t.conflicts_source_user_prefix} {failure.item_id}
                </span>
                <span className="text-muted-foreground">{migrationReasonLabel(t, failure.reason)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {isPartial && session.conflicts > 0 && (
        <ConflictsPanel
          sessionId={session.id}
          conflictCount={session.conflicts}
          onSessionUpdate={onSessionUpdate}
          t={t}
        />
      )}

      {isPartial && (
        <Card padding="md">
          <p className="text-xs text-muted-foreground mb-3">{t.resume_after_resolution_notice}</p>
          <button
            type="button"
            onClick={handleResume}
            disabled={resuming}
            className={buttonVariants({ variant: "primary", className: "disabled:opacity-40" })}
          >
            {resuming ? t.resuming : t.resume_button}
          </button>
          {resumeError && <p className="mt-3 text-xs text-accent-bright">{resumeError}</p>}
        </Card>
      )}

      <ResetButton t={t} onReset={onReset} />
    </div>
  );
}

function ReportStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="bg-background/40 border border-border rounded-lg px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-2xl font-bold">{value}</div>
    </div>
  );
}

function ResetButton({ t, onReset }: { t: Translations["admin_migration"]; onReset: () => void }) {
  return (
    <button
      type="button"
      onClick={onReset}
      className={buttonVariants({ variant: "secondary" })}
    >
      {t.start_new_migration_button}
    </button>
  );
}
