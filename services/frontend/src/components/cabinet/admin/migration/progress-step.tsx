"use client";

import { useState } from "react";
import { useEventSource } from "@/hooks/use-event-source";
import { migrationStatusLabel } from "@/lib/migration-labels";
import type { Translations } from "@/lib/i18n";
import type { MigrationItemOut, MigrationSessionOut } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface ProgressStepProps {
  session: MigrationSessionOut;
  t: Translations["admin_migration"];
  onSessionUpdate: (session: MigrationSessionOut) => void;
}

interface ProgressEvent {
  processed: number;
  successful: number;
  merged: number;
  skipped: number;
  conflicts: number;
  failed: number;
  current_source_user_id: number;
  stage: string;
}

async function refreshSession(id: number): Promise<MigrationSessionOut | null> {
  const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${id}`);
  if (!res.ok) return null;
  return res.json();
}

export function ProgressStep({ session, t, onSessionUpdate }: ProgressStepProps) {
  const [live, setLive] = useState<ProgressEvent | null>(null);
  const [stopping, setStopping] = useState(false);
  const [resuming, setResuming] = useState(false);
  const [failedItems, setFailedItems] = useState<MigrationItemOut[] | null>(null);
  const [retrying, setRetrying] = useState<number | null>(null);

  const streamUrl =
    session.status === "running" || session.status === "stop_requested" || session.status === "reconciling"
      ? `/api/cabinet/admin/migrations/bedolaga/${session.id}/stream`
      : null;

  useEventSource(streamUrl, {
    connected: async () => {
      const refreshed = await refreshSession(session.id);
      if (refreshed) onSessionUpdate(refreshed);
    },
    progress: (data) => setLive(data as unknown as ProgressEvent),
    status: async () => {
      const refreshed = await refreshSession(session.id);
      if (refreshed) onSessionUpdate(refreshed);
    },
    completed: async () => {
      const refreshed = await refreshSession(session.id);
      if (refreshed) onSessionUpdate(refreshed);
    },
  });

  async function handleStop() {
    setStopping(true);
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/stop`, { method: "POST" });
      if (res.ok) onSessionUpdate(await res.json());
    } finally {
      setStopping(false);
    }
  }

  async function handleResume() {
    setResuming(true);
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/resume`, { method: "POST" });
      if (res.ok) onSessionUpdate(await res.json());
    } finally {
      setResuming(false);
    }
  }

  async function loadFailed() {
    const res = await fetch(
      `/api/cabinet/admin/migrations/bedolaga/${session.id}/items?status_filter=failed&limit=200`
    );
    if (res.ok) setFailedItems(await res.json());
  }

  async function retryItem(itemId: number) {
    setRetrying(itemId);
    try {
      const res = await fetch(
        `/api/cabinet/admin/migrations/bedolaga/${session.id}/items/${itemId}/retry`,
        { method: "POST" }
      );
      if (res.ok) {
        setFailedItems((prev) => (prev ? prev.filter((item) => item.id !== itemId) : prev));
        const refreshed = await refreshSession(session.id);
        if (refreshed) onSessionUpdate(refreshed);
      }
    } finally {
      setRetrying(null);
    }
  }

  const processed = live?.processed ?? session.processed;
  const total = session.total_selected || 1;
  const percent = Math.min(100, Math.round((processed / total) * 100));

  return (
    <div className="space-y-6">
      <Card>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-base font-semibold">{migrationStatusLabel(t, session.status)}</h2>
          <span className="text-sm text-muted-foreground">
            {processed} / {session.total_selected}
          </span>
        </div>
        <div className="h-2 rounded-full bg-background/60 overflow-hidden mb-4">
          <div
            className="h-full bg-gradient-accent transition-[width] duration-500 ease-out"
            style={{ width: `${percent}%` }}
          />
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-sm">
          <ProgressStat label={t.stat_successful} value={live?.successful ?? session.successful} />
          <ProgressStat label={t.stat_merged} value={live?.merged ?? session.merged} />
          <ProgressStat label={t.stat_skipped} value={live?.skipped ?? session.skipped} />
          <ProgressStat label={t.stat_conflicts} value={live?.conflicts ?? session.conflicts} />
          <ProgressStat label={t.stat_failed} value={live?.failed ?? session.failed} />
        </div>

        <div className="flex flex-wrap gap-3 mt-5">
          {session.status === "running" && (
            <button
              type="button"
              onClick={handleStop}
              disabled={stopping}
              className={buttonVariants({ variant: "secondary", size: "sm" })}
            >
              {stopping ? t.stopping : t.stop_button}
            </button>
          )}
          {session.status === "stopped" && (
            <button
              type="button"
              onClick={handleResume}
              disabled={resuming}
              className={buttonVariants({ variant: "primary", className: "disabled:opacity-40" })}
            >
              {resuming ? t.resuming : t.resume_button}
            </button>
          )}
          {(session.status === "stopped" || session.status === "running") && session.failed > 0 && (
            <button
              type="button"
              onClick={loadFailed}
              className={buttonVariants({ variant: "secondary", size: "sm", className: "text-muted-foreground" })}
            >
              {t.show_failed_button}
            </button>
          )}
        </div>
      </Card>

      {failedItems && (
        <Card padding="md">
          <h3 className="text-sm font-semibold mb-3">{t.failed_items_heading}</h3>
          <div className="space-y-2">
            {failedItems.map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between gap-3 rounded-lg border border-border bg-background/40 px-3 py-2"
              >
                <div className="text-xs">
                  <span className="font-medium">
                    {t.conflicts_source_user_prefix} {item.source_user_id}
                  </span>
                  <span className="text-muted-foreground ml-2">{item.error_code}</span>
                </div>
                <button
                  type="button"
                  onClick={() => retryItem(item.id)}
                  disabled={retrying === item.id}
                  className="shrink-0 text-xs px-3 py-1.5 rounded-md border border-border hover:bg-muted transition-colors disabled:opacity-50"
                >
                  {retrying === item.id ? t.retrying : t.retry_button}
                </button>
              </div>
            ))}
            {failedItems.length === 0 && <p className="text-xs text-muted-foreground">{t.failed_items_empty}</p>}
          </div>
        </Card>
      )}
    </div>
  );
}

function ProgressStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="bg-background/40 border border-border rounded-lg px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-2xl font-bold">{value}</div>
    </div>
  );
}
