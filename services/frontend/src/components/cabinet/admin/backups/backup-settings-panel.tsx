"use client";

import { useState } from "react";
import { Check, KeyRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { CopyOutline } from "@/components/ui/copy-outline";
import { Switch } from "@/components/ui/switch";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import {
  generateBackupPassword,
  isValidBackupTime,
  parseBackupCompression,
  parseBackupRetention,
} from "@/lib/admin-backups";
import type { AdminBackupSettings } from "@/lib/api";
import type { Translations } from "@/lib/i18n";

interface BackupSettingsPanelProps {
  settings: AdminBackupSettings | null;
  onSettingsChange: (settings: AdminBackupSettings) => void;
  t: Translations["admin_backups"];
}

const inputClass = "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";

function errorMessage(code: string | null | undefined, t: Translations["admin_backups"]): string {
  const key = code as keyof Translations["admin_backups"]["errors"];
  return key && key in t.errors ? t.errors[key] : t.errors.generic;
}

function settingsDraft(settings: AdminBackupSettings) {
  return {
    database_time: settings.database_time,
    local_retention_days: String(settings.local_retention_days),
    compression_level: String(settings.compression_level),
    telegram_notify: settings.telegram_notify,
    telegram_send_file: settings.telegram_send_file,
  };
}

export function BackupSettingsPanel({ settings, onSettingsChange, t }: BackupSettingsPanelProps) {
  const [draft, setDraft] = useState(() => settings ? settingsDraft(settings) : null);
  const [password, setPassword] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(settings ? null : t.errors.backup_settings_unavailable);
  const { copied, showCopied } = useCopyFeedback();

  async function reload() {
    setPending(true);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/backups/settings", { cache: "no-store" });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(errorMessage(body?.error, t));
        return;
      }
      onSettingsChange(body as AdminBackupSettings);
      setDraft(settingsDraft(body as AdminBackupSettings));
    } catch {
      setError(t.errors.unavailable_error);
    } finally {
      setPending(false);
    }
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!draft) return;
    if (!isValidBackupTime(draft.database_time)) {
      setError(t.settings.invalid_time);
      return;
    }
    const retention = parseBackupRetention(draft.local_retention_days);
    if (retention === null) {
      setError(t.settings.invalid_retention);
      return;
    }
    const compression = parseBackupCompression(draft.compression_level);
    if (compression === null) {
      setError(t.settings.invalid_compression);
      return;
    }

    setPending(true);
    setNotice(null);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/backups/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          database_time: draft.database_time.trim(),
          local_retention_days: retention,
          compression_level: compression,
          telegram_notify: draft.telegram_notify,
          telegram_send_file: draft.telegram_send_file,
          ...(password !== null ? { password } : {}),
        }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(errorMessage(body?.error, t));
        return;
      }
      onSettingsChange(body as AdminBackupSettings);
      setDraft(settingsDraft(body as AdminBackupSettings));
      setPassword(null);
      setNotice(t.common.saved);
    } catch {
      setError(t.errors.unavailable_error);
    } finally {
      setPending(false);
    }
  }

  function generate() {
    setPassword(generateBackupPassword());
    setNotice(t.settings.password_generated_note);
    setError(null);
  }

  function clearPassword() {
    setPassword("");
    setNotice(t.settings.password_cleared_note);
    setError(null);
  }

  async function copyPassword() {
    if (!password) return;
    try {
      await navigator.clipboard.writeText(password);
      showCopied();
    } catch {
      setError(t.errors.generic);
    }
  }

  if (!settings || !draft) {
    return (
      <Card>
        <p className="text-sm text-muted-foreground">{error ?? t.errors.backup_settings_unavailable}</p>
        <Button type="button" variant="secondary" size="sm" className="mt-3" onClick={() => void reload()} disabled={pending}>
          {t.common.refresh}
        </Button>
      </Card>
    );
  }

  const passwordConfigured = settings.password_configured;

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-5 flex items-start gap-3">
          <KeyRound size={20} className="mt-0.5 shrink-0 text-accent-bright" />
          <div>
            <h2 className="text-base font-semibold">{t.settings.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.settings.description}</p>
          </div>
        </div>

        <form onSubmit={(event) => void save(event)} className="space-y-5">
          <section className="space-y-4">
            <h3 className="text-sm font-semibold">{t.settings.schedule_heading}</h3>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div>
                <label htmlFor="backup-database-time" className="mb-1.5 block text-xs text-muted-foreground">
                  {t.settings.database_time_label}
                </label>
                <input
                  id="backup-database-time"
                  value={draft.database_time}
                  onChange={(event) => setDraft((current) => current ? { ...current, database_time: event.target.value } : current)}
                  placeholder="04:00"
                  inputMode="numeric"
                  maxLength={5}
                  disabled={pending}
                  className={inputClass}
                />
                <p className="mt-1 text-xs text-muted-foreground">{t.settings.database_time_hint}</p>
              </div>
              <div>
                <label htmlFor="backup-local-retention" className="mb-1.5 block text-xs text-muted-foreground">
                  {t.settings.local_retention_label}
                </label>
                <input
                  id="backup-local-retention"
                  value={draft.local_retention_days}
                  onChange={(event) => setDraft((current) => current ? { ...current, local_retention_days: event.target.value } : current)}
                  inputMode="numeric"
                  disabled={pending}
                  className={inputClass}
                />
                <p className="mt-1 text-xs text-muted-foreground">{t.settings.retention_hint}</p>
              </div>
              <div>
                <label htmlFor="backup-compression" className="mb-1.5 block text-xs text-muted-foreground">
                  {t.settings.compression_label}
                </label>
                <input
                  id="backup-compression"
                  value={draft.compression_level}
                  onChange={(event) => setDraft((current) => current ? { ...current, compression_level: event.target.value } : current)}
                  inputMode="numeric"
                  disabled={pending}
                  className={inputClass}
                />
                <p className="mt-1 text-xs text-muted-foreground">{t.settings.compression_hint}</p>
              </div>
            </div>
            <p className="text-xs text-muted-foreground">{t.settings.logs_schedule_note}</p>
          </section>

          <section className="space-y-3">
            <h3 className="text-sm font-semibold">{t.settings.telegram_heading}</h3>
            <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5">
              <div>
                <div className="text-sm font-medium">{t.settings.telegram_notify_label}</div>
                <div className="mt-1 text-xs text-muted-foreground">{t.settings.telegram_notify_hint}</div>
              </div>
              <Switch
                checked={draft.telegram_notify}
                onCheckedChange={(telegram_notify) => setDraft((current) => current ? { ...current, telegram_notify } : current)}
                disabled={pending}
                ariaLabel={t.settings.telegram_notify_label}
              />
            </div>
            <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5">
              <div>
                <div className="text-sm font-medium">{t.settings.telegram_send_file_label}</div>
                <div className="mt-1 text-xs text-muted-foreground">{t.settings.telegram_send_file_hint}</div>
              </div>
              <Switch
                checked={draft.telegram_send_file}
                onCheckedChange={(telegram_send_file) => setDraft((current) => current ? { ...current, telegram_send_file } : current)}
                disabled={pending}
                ariaLabel={t.settings.telegram_send_file_label}
              />
            </div>
          </section>

          <section className="space-y-3 rounded-lg border border-border bg-background/40 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-sm font-semibold">{t.settings.password_heading}</h3>
              <Badge variant={passwordConfigured ? "default" : "accent"}>
                {passwordConfigured ? t.settings.password_configured : t.settings.password_missing}
              </Badge>
            </div>
            <p className="text-xs text-amber-500">{t.settings.password_warning}</p>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="secondary" size="sm" onClick={generate} disabled={pending}>
                {passwordConfigured ? t.settings.password_regenerate : t.settings.password_generate}
              </Button>
              {passwordConfigured && password === null && (
                <Button type="button" variant="ghost" size="sm" onClick={clearPassword} disabled={pending}>
                  {t.settings.password_clear}
                </Button>
              )}
            </div>

            {password !== null && password !== "" && (
              <div className="space-y-2">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-stretch">
                  <code className="min-w-0 flex-1 break-all rounded-md border border-border bg-background/60 px-3 py-2 text-xs">
                    {password}
                  </code>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => void copyPassword()}
                    className={copied ? "copy-outline inline-flex items-center gap-2" : "inline-flex items-center gap-2"}
                  >
                    {copied && <CopyOutline />}
                    {copied ? t.common.copied : t.common.copy}
                  </Button>
                </div>
                <p className="text-xs text-muted-foreground">{t.settings.password_generated_note}</p>
              </div>
            )}
            {password === "" && <p className="text-xs text-amber-500">{t.settings.password_cleared_note}</p>}
            <p className="text-xs text-muted-foreground">{t.settings.old_password_warning}</p>
            <p className="text-xs text-muted-foreground">{t.settings.env_warning}</p>
          </section>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={pending}>
              {pending ? t.common.saving : t.settings.save_button}
            </Button>
            {notice && notice !== t.common.saved && <span className="text-xs text-muted-foreground">{notice}</span>}
            {notice === t.common.saved && (
              <span className="inline-flex items-center gap-1 text-xs text-green-500">
                <Check size={14} />{t.common.saved}
              </span>
            )}
          </div>
          {error && <p className="text-sm text-accent-bright">{error}</p>}
        </form>
      </Card>
    </div>
  );
}
