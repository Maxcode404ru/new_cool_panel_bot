"use client";

import { useEffect, useState } from "react";
import { KeyRound } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import { Switch } from "@/components/ui/switch";
import { BackupStorageForm } from "@/components/cabinet/admin/backups/backup-storage-form";
import { resolveBackupDraft } from "@/lib/admin-backups";
import { formatDateTime } from "@/lib/format";
import type { AdminBackupSettings, AdminBackupStorage } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface BackupIntegrationPanelProps {
  settings: AdminBackupSettings | null;
  storages: AdminBackupStorage[] | null;
  onSettingsChange: (settings: AdminBackupSettings) => void;
  onStoragesChange: (storages: AdminBackupStorage[]) => void;
  t: Translations["admin_backups"];
  lang: Locale;
}

const inputClass = "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
const TELEGRAM_TARGET = /^-?[1-9][0-9]*(?::[1-9][0-9]*)?$/;

function errorMessage(code: string | null | undefined, t: Translations["admin_backups"]): string {
  const key = code as keyof Translations["admin_backups"]["errors"];
  return key && key in t.errors ? t.errors[key] : t.errors.generic;
}

async function readError(response: Response): Promise<string> {
  const body = await response.json().catch(() => null);
  return typeof body?.error === "string" ? body.error : "request_failed";
}

export function BackupIntegrationPanel({
  settings,
  storages,
  onSettingsChange,
  onStoragesChange,
  t,
  lang,
}: BackupIntegrationPanelProps) {
  const [editing, setEditing] = useState<AdminBackupStorage | "new" | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AdminBackupStorage | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [testPending, setTestPending] = useState<number | null>(null);
  const [testResult, setTestResult] = useState<{ id: number; ok: boolean; message: string } | null>(null);
  const [pitrDraft, setPitrDraft] = useState(settings?.pitr_storage_id ? String(settings.pitr_storage_id) : "");
  const [pitrTouched, setPitrTouched] = useState(false);
  const [pitrPending, setPitrPending] = useState(false);
  const [pitrError, setPitrError] = useState<string | null>(null);
  const [pitrNotice, setPitrNotice] = useState<string | null>(null);
  const [telegramDraft, setTelegramDraft] = useState(settings?.telegram_target ?? "");
  const [telegramTouched, setTelegramTouched] = useState(false);
  const [telegramPending, setTelegramPending] = useState(false);
  const [telegramError, setTelegramError] = useState<string | null>(null);
  const [telegramNotice, setTelegramNotice] = useState<string | null>(null);
  const [draftsInitialized, setDraftsInitialized] = useState(Boolean(settings));

  useEffect(() => {
    if (!settings) {
      setDraftsInitialized(false);
      return;
    }
    setPitrDraft((current) => resolveBackupDraft(
      current,
      settings.pitr_storage_id ? String(settings.pitr_storage_id) : "",
      pitrTouched,
    ));
    setTelegramDraft((current) => resolveBackupDraft(
      current,
      settings.telegram_target ?? "",
      telegramTouched,
    ));
    setDraftsInitialized(true);
  }, [settings, pitrTouched, telegramTouched]);

  async function reload() {
    setPending(true);
    setError(null);
    try {
      const [settingsResponse, storagesResponse] = await Promise.all([
        fetch("/api/cabinet/admin/backups/settings", { cache: "no-store" }),
        fetch("/api/cabinet/admin/backups/storages", { cache: "no-store" }),
      ]);
      if (!settingsResponse.ok) {
        setError(errorMessage(await readError(settingsResponse), t));
        return;
      }
      const nextSettings = await settingsResponse.json() as AdminBackupSettings;
      onSettingsChange(nextSettings);
      setPitrDraft(nextSettings.pitr_storage_id ? String(nextSettings.pitr_storage_id) : "");
      setTelegramDraft(nextSettings.telegram_target ?? "");
      setPitrTouched(false);
      setTelegramTouched(false);
      setDraftsInitialized(true);
      if (storagesResponse.ok) onStoragesChange(await storagesResponse.json() as AdminBackupStorage[]);
    } catch {
      setError(t.errors.unavailable_error);
    } finally {
      setPending(false);
    }
  }

  async function toggleStorage(storage: AdminBackupStorage, enabled: boolean) {
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      const response = await fetch(`/api/cabinet/admin/backups/storages/${storage.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      if (!response.ok) {
        setError(errorMessage(await readError(response), t));
        return;
      }
      const updated = await response.json() as AdminBackupStorage;
      onStoragesChange((storages ?? []).map((item) => item.id === updated.id ? updated : item));
    } catch {
      setError(t.errors.unavailable_error);
    } finally {
      setPending(false);
    }
  }

  async function testStorage(storage: AdminBackupStorage) {
    setTestPending(storage.id);
    setTestResult(null);
    setError(null);
    try {
      const response = await fetch(`/api/cabinet/admin/backups/storages/${storage.id}/test`, { method: "POST" });
      if (!response.ok) {
        setTestResult({ id: storage.id, ok: false, message: errorMessage(await readError(response), t) });
        return;
      }
      setTestResult({ id: storage.id, ok: true, message: t.integration.test_ok });
    } catch {
      setTestResult({ id: storage.id, ok: false, message: t.errors.unavailable_error });
    } finally {
      setTestPending(null);
    }
  }

  async function removeStorage() {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setDeleteTarget(null);
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      const response = await fetch(`/api/cabinet/admin/backups/storages/${target.id}`, { method: "DELETE" });
      if (!response.ok) {
        const code = await readError(response);
        setError(code === "pitr_storage_in_use"
          ? t.integration.delete_pitr_blocked
          : errorMessage(code, t));
        return;
      }
      onStoragesChange((storages ?? []).filter((item) => item.id !== target.id));
      if (editing !== "new" && editing?.id === target.id) setEditing(null);
      setNotice(t.common.saved);
    } catch {
      setError(t.errors.unavailable_error);
    } finally {
      setPending(false);
    }
  }

  function storageSaved(storage: AdminBackupStorage) {
    const current = storages ?? [];
    onStoragesChange(current.some((item) => item.id === storage.id)
      ? current.map((item) => item.id === storage.id ? storage : item)
      : [...current, storage]);
    setEditing(null);
    setError(null);
    setNotice(t.integration.storage_saved);
  }

  async function savePitr() {
    setPitrPending(true);
    setPitrError(null);
    setPitrNotice(null);
    try {
      const response = await fetch("/api/cabinet/admin/backups/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pitr_storage_id: pitrDraft ? Number(pitrDraft) : null }),
      });
      if (!response.ok) {
        setPitrError(errorMessage(await readError(response), t));
        return;
      }
      const body = await response.json() as AdminBackupSettings;
      onSettingsChange(body);
      setPitrDraft(body.pitr_storage_id ? String(body.pitr_storage_id) : "");
      setPitrTouched(false);
      setDraftsInitialized(true);
      setPitrNotice(t.integration.pitr_saved);
    } catch {
      setPitrError(t.errors.unavailable_error);
    } finally {
      setPitrPending(false);
    }
  }

  async function saveTelegram() {
    const target = telegramDraft.trim();
    if (target && !TELEGRAM_TARGET.test(target)) {
      setTelegramError(t.errors.invalid_telegram_target);
      return;
    }
    setTelegramPending(true);
    setTelegramError(null);
    setTelegramNotice(null);
    try {
      const response = await fetch("/api/cabinet/admin/backups/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ telegram_target: target || null }),
      });
      if (!response.ok) {
        setTelegramError(errorMessage(await readError(response), t));
        return;
      }
      const body = await response.json() as AdminBackupSettings;
      onSettingsChange(body);
      setTelegramDraft(body.telegram_target ?? "");
      setTelegramTouched(false);
      setDraftsInitialized(true);
      setTelegramNotice(t.integration.telegram_saved);
    } catch {
      setTelegramError(t.errors.unavailable_error);
    } finally {
      setTelegramPending(false);
    }
  }

  const selectedPitrId = settings?.pitr_storage_id ?? null;
  const operatorInstruction = pitrError === t.errors.pitr_switch_requires_operator
    ? t.integration.pitr_operator_instruction
    : null;

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-5 flex items-start gap-3">
          <KeyRound size={20} className="mt-0.5 shrink-0 text-accent-bright" />
          <div>
            <h2 className="text-base font-semibold">{t.integration.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.integration.description}</p>
          </div>
        </div>

        <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold">{t.integration.storages_heading}</h3>
            <p className="mt-1 max-w-2xl text-xs text-muted-foreground">{t.integration.storages_description}</p>
          </div>
          <div className="flex gap-2">
            <Button type="button" variant="secondary" size="xs" onClick={() => void reload()} disabled={pending}>
              {t.common.refresh}
            </Button>
            <Button type="button" size="xs" onClick={() => setEditing("new")} disabled={pending}>
              {t.integration.add_storage}
            </Button>
          </div>
        </div>

        {!storages ? (
          <p className="text-sm text-muted-foreground">{t.errors.unavailable_error}</p>
        ) : storages.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t.integration.storages_empty}</p>
        ) : (
          <div className="space-y-2">
            {storages.map((storage) => (
              <div key={storage.id} className="rounded-lg border border-border bg-background/40 px-3 py-3">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{storage.name}</span>
                      <Badge variant={storage.enabled ? "default" : "accent"}>
                        {storage.enabled ? t.common.enabled : t.common.disabled}
                      </Badge>
                      {selectedPitrId === storage.id && <Badge variant="accent">{t.integration.pitr_badge}</Badge>}
                      <Badge variant={storage.access_configured && storage.secret_configured ? "default" : "accent"}>
                        {storage.access_configured && storage.secret_configured
                          ? t.integration.credentials_ready
                          : t.integration.credentials_missing}
                      </Badge>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
                      <span>{storage.endpoint ?? "—"}</span>
                      <span>{storage.bucket ?? "—"}</span>
                      <span>{storage.prefix}</span>
                      <span>{storage.region}</span>
                      <span>
                        {t.integration.retention}: {storage.retention_days === 0
                          ? t.common.unlimited
                          : t.common.days.replace("{count}", String(storage.retention_days))}
                      </span>
                      <span>{formatDateTime(storage.created_at, lang)}</span>
                    </div>
                    {testResult?.id === storage.id && (
                      <p className={`mt-2 text-xs ${testResult.ok ? "text-green-500" : "text-accent-bright"}`}>
                        {testResult.message}
                      </p>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <Switch
                      checked={storage.enabled}
                      onCheckedChange={(enabled) => void toggleStorage(storage, enabled)}
                      disabled={pending}
                      ariaLabel={`${t.integration.enabled_label}: ${storage.name}`}
                    />
                    <Button type="button" variant="secondary" size="xs" onClick={() => void testStorage(storage)} disabled={testPending !== null || pending}>
                      {testPending === storage.id ? t.integration.testing : t.integration.test_button}
                    </Button>
                    <Button type="button" variant="secondary" size="xs" onClick={() => setEditing(storage)} disabled={pending}>
                      {t.common.edit}
                    </Button>
                    <Button type="button" variant="ghost" size="xs" className="hover:text-accent-bright" onClick={() => setDeleteTarget(storage)} disabled={pending}>
                      {t.common.delete}
                    </Button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
        {error && <p className="mt-3 text-sm text-accent-bright">{error}</p>}
        {notice && <p className="mt-3 text-xs text-green-500">{notice}</p>}

        {editing && (
          <BackupStorageForm
            storage={editing === "new" ? null : editing}
            onSaved={storageSaved}
            onClose={() => setEditing(null)}
            t={t}
          />
        )}
      </Card>

      <Card>
        <div className="mb-4">
          <h3 className="text-sm font-semibold">{t.integration.pitr_heading}</h3>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.integration.pitr_description}</p>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <div>
            <label htmlFor="backup-pitr-target" className="mb-1.5 block text-xs text-muted-foreground">
              {t.integration.pitr_target_label}
            </label>
            <select
              id="backup-pitr-target"
              value={pitrDraft}
              onChange={(event) => {
                setPitrDraft(event.target.value);
                setPitrTouched(true);
              }}
              disabled={pitrPending || !settings || !draftsInitialized}
              className={inputClass}
            >
              <option value="">{t.integration.pitr_none}</option>
              {(storages ?? []).map((storage) => (
                <option key={storage.id} value={String(storage.id)}>{storage.name}</option>
              ))}
            </select>
          </div>
          <Button type="button" variant="secondary" size="sm" onClick={() => void savePitr()} disabled={pitrPending || !settings || !draftsInitialized}>
            {pitrPending ? t.common.saving : t.integration.pitr_save}
          </Button>
        </div>
        <p className="mt-3 text-xs text-muted-foreground">{t.integration.pitr_operator_instruction}</p>
        {operatorInstruction && (
          <div className="mt-3 rounded-lg border border-amber-500/30 bg-background/40 p-3 text-xs text-amber-500">
            {operatorInstruction}
          </div>
        )}
        {pitrError && pitrError !== t.errors.pitr_switch_requires_operator && (
          <p className="mt-3 text-sm text-accent-bright">{pitrError}</p>
        )}
        {pitrNotice && <p className="mt-3 text-xs text-green-500">{pitrNotice}</p>}
      </Card>

      <Card>
        <div className="mb-4">
          <h3 className="text-sm font-semibold">{t.integration.telegram_heading}</h3>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.integration.telegram_description}</p>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <div>
            <label htmlFor="backup-telegram-target" className="mb-1.5 block text-xs text-muted-foreground">
              {t.integration.telegram_target_label}
            </label>
            <input
              id="backup-telegram-target"
              value={telegramDraft}
              onChange={(event) => {
                setTelegramDraft(event.target.value);
                setTelegramTouched(true);
              }}
              maxLength={128}
              placeholder="-1001234567890:42"
              disabled={telegramPending || !settings || !draftsInitialized}
              className={inputClass}
            />
            <p className="mt-1 text-xs text-muted-foreground">{t.integration.telegram_target_hint}</p>
          </div>
          <Button type="button" variant="secondary" size="sm" onClick={() => void saveTelegram()} disabled={telegramPending || !settings || !draftsInitialized}>
            {telegramPending ? t.common.saving : t.common.save}
          </Button>
        </div>
        <p className="mt-3 text-xs text-muted-foreground">{t.integration.switch_settings_note}</p>
        {telegramError && <p className="mt-3 text-sm text-accent-bright">{telegramError}</p>}
        {telegramNotice && <p className="mt-3 text-xs text-green-500">{telegramNotice}</p>}
      </Card>

      {deleteTarget && (
        <ConfirmModal
          heading={t.integration.delete_heading}
          description={t.integration.delete_description.replace("{name}", deleteTarget.name)}
          confirmLabel={t.common.delete}
          cancelLabel={t.common.cancel}
          onConfirm={() => void removeStorage()}
          onCancel={() => setDeleteTarget(null)}
        />
      )}
    </div>
  );
}
