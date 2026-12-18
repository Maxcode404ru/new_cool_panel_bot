"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Switch } from "@/components/ui/switch";
import { parseBackupRetention } from "@/lib/admin-backups";
import type { AdminBackupStorage, AdminBackupStorageUpdate } from "@/lib/api";
import type { Translations } from "@/lib/i18n";

interface BackupStorageFormProps {
  storage: AdminBackupStorage | null;
  onSaved: (storage: AdminBackupStorage) => void;
  onClose: () => void;
  t: Translations["admin_backups"];
}

const inputClass = "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";

function errorMessage(code: string | null | undefined, t: Translations["admin_backups"]): string {
  const key = code as keyof Translations["admin_backups"]["errors"];
  return key && key in t.errors ? t.errors[key] : t.errors.generic;
}

async function saveStorage(
  storage: AdminBackupStorage | null,
  payload: AdminBackupStorageUpdate,
): Promise<AdminBackupStorage> {
  const response = await fetch(
    storage
      ? `/api/cabinet/admin/backups/storages/${storage.id}`
      : "/api/cabinet/admin/backups/storages",
    {
      method: storage ? "PATCH" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "request_failed");
  return body as AdminBackupStorage;
}

export function BackupStorageForm({ storage, onSaved, onClose, t }: BackupStorageFormProps) {
  const [name, setName] = useState(storage?.name ?? "");
  const [endpoint, setEndpoint] = useState(storage?.endpoint ?? "");
  const [bucket, setBucket] = useState(storage?.bucket ?? "");
  const [prefix, setPrefix] = useState(storage?.prefix ?? "ttxvpn-backup");
  const [region, setRegion] = useState(storage?.region ?? "us-east-1");
  const [enabled, setEnabled] = useState(storage?.enabled ?? false);
  const [retentionDays, setRetentionDays] = useState(String(storage?.retention_days ?? 3));
  const [accessTouched, setAccessTouched] = useState(false);
  const [secretTouched, setSecretTouched] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);

  function credentialValue(field: "access_key" | "secret_key"): string {
    const input = formRef.current?.elements.namedItem(field);
    return input instanceof HTMLInputElement ? input.value : "";
  }

  function clearCredentials() {
    for (const field of ["access_key", "secret_key"]) {
      const input = formRef.current?.elements.namedItem(field);
      if (input instanceof HTMLInputElement) input.value = "";
    }
    setAccessTouched(true);
    setSecretTouched(true);
    setError(null);
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    const trimmedName = name.trim();
    const trimmedBucket = bucket.trim();
    const trimmedRegion = region.trim();
    if (!trimmedName || !trimmedBucket || !trimmedRegion) {
      setError(t.integration.storage_required);
      return;
    }
    const retention = parseBackupRetention(retentionDays);
    if (retention === null) {
      setError(t.errors.invalid_backup_retention);
      return;
    }

    const accessKey = credentialValue("access_key");
    const secretKey = credentialValue("secret_key");
    if (!storage && (!accessKey || !secretKey)) {
      setError(t.integration.credentials_required);
      return;
    }

    const normalizedEndpoint = endpoint.trim() || null;
    const normalizedPrefix = prefix.trim().replace(/^\/+|\/+$/g, "");

    let payload: AdminBackupStorageUpdate;
    if (!storage) {
      payload = {
        name: trimmedName,
        endpoint: normalizedEndpoint,
        bucket: trimmedBucket,
        prefix: normalizedPrefix || "ttxvpn-backup",
        region: trimmedRegion,
        enabled,
        retention_days: retention,
        access_key: accessKey,
        secret_key: secretKey,
      };
    } else {
      payload = {};
      if (trimmedName !== storage.name) payload.name = trimmedName;
      if (normalizedEndpoint !== storage.endpoint) payload.endpoint = normalizedEndpoint;
      if (trimmedBucket !== storage.bucket) payload.bucket = trimmedBucket;
      if (normalizedPrefix !== storage.prefix) payload.prefix = normalizedPrefix;
      if (trimmedRegion !== storage.region) payload.region = trimmedRegion;
      if (enabled !== storage.enabled) payload.enabled = enabled;
      if (retention !== storage.retention_days) payload.retention_days = retention;
      if (accessTouched) payload.access_key = accessKey;
      if (secretTouched) payload.secret_key = secretKey;
      if (Object.keys(payload).length === 0) {
        setError(t.integration.no_changes);
        return;
      }
    }

    setPending(true);
    setError(null);
    try {
      const result = await saveStorage(storage, payload);
      onSaved(result);
    } catch (failure) {
      const code = failure instanceof Error ? failure.message : null;
      setError(code === "pitr_switch_requires_operator"
        ? t.integration.pitr_operator_instruction
        : errorMessage(code, t));
    } finally {
      setPending(false);
    }
  }

  return (
    <Modal onClose={onClose} closeLabel={t.common.close} width="lg" labelledBy="backup-storage-form-heading">
      <h2 id="backup-storage-form-heading" className="mb-2 text-base font-semibold">
        {storage ? t.integration.form_edit_heading : t.integration.form_create_heading}
      </h2>
      <p className="mb-5 text-sm text-muted-foreground">{t.integration.credentials_hint}</p>

      <form ref={formRef} onSubmit={(event) => void save(event)} className="space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="backup-storage-name" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.name_label}</label>
            <input id="backup-storage-name" value={name} onChange={(event) => setName(event.target.value)} maxLength={128} disabled={pending} className={inputClass} />
          </div>
          <div>
            <label htmlFor="backup-storage-region" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.region_label}</label>
            <input id="backup-storage-region" value={region} onChange={(event) => setRegion(event.target.value)} maxLength={64} disabled={pending} className={inputClass} />
          </div>
          <div>
            <label htmlFor="backup-storage-endpoint" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.endpoint_label}</label>
            <input id="backup-storage-endpoint" value={endpoint} onChange={(event) => setEndpoint(event.target.value)} maxLength={512} placeholder="https://s3.example.com" disabled={pending} className={inputClass} />
            <p className="mt-1 text-xs text-muted-foreground">{t.integration.endpoint_hint}</p>
          </div>
          <div>
            <label htmlFor="backup-storage-bucket" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.bucket_label}</label>
            <input id="backup-storage-bucket" value={bucket} onChange={(event) => setBucket(event.target.value)} maxLength={256} disabled={pending} className={inputClass} />
          </div>
          <div>
            <label htmlFor="backup-storage-prefix" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.prefix_label}</label>
            <input id="backup-storage-prefix" value={prefix} onChange={(event) => setPrefix(event.target.value)} maxLength={256} disabled={pending} className={inputClass} />
          </div>
          <div>
            <label htmlFor="backup-storage-retention" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.retention_label}</label>
            <input id="backup-storage-retention" value={retentionDays} onChange={(event) => setRetentionDays(event.target.value)} inputMode="numeric" disabled={pending} className={inputClass} />
            <p className="mt-1 text-xs text-muted-foreground">{t.integration.retention_hint}</p>
          </div>
        </div>

        <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5">
          <div className="text-sm font-medium">{t.integration.enabled_label}</div>
          <Switch checked={enabled} onCheckedChange={setEnabled} disabled={pending} ariaLabel={t.integration.enabled_label} />
        </div>

        <div className="space-y-3 rounded-lg border border-border bg-background/40 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">{t.integration.credentials_heading}</h3>
            <Button type="button" variant="ghost" size="xs" onClick={clearCredentials} disabled={pending}>
              {t.integration.clear_credentials}
            </Button>
          </div>
          <div>
            <label htmlFor="backup-storage-access" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.access_key_label}</label>
            <input
              id="backup-storage-access"
              name="access_key"
              type="password"
              autoComplete="new-password"
              onChange={() => setAccessTouched(true)}
              placeholder={storage?.access_configured ? t.integration.replace_placeholder : t.integration.unset_placeholder}
              disabled={pending}
              className={inputClass}
            />
          </div>
          <div>
            <label htmlFor="backup-storage-secret" className="mb-1.5 block text-xs text-muted-foreground">{t.integration.secret_key_label}</label>
            <input
              id="backup-storage-secret"
              name="secret_key"
              type="password"
              autoComplete="new-password"
              onChange={() => setSecretTouched(true)}
              placeholder={storage?.secret_configured ? t.integration.replace_placeholder : t.integration.unset_placeholder}
              disabled={pending}
              className={inputClass}
            />
          </div>
        </div>

        {error && <p className="text-sm text-accent-bright">{error}</p>}

        <div className="flex gap-2">
          <Button type="button" variant="secondary" size="md" className="flex-1" onClick={onClose} disabled={pending}>
            {t.common.cancel}
          </Button>
          <Button type="submit" size="md" className="flex-1" disabled={pending}>
            {pending ? t.common.saving : t.integration.save_storage}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
