"use client";

import { useRef, useState } from "react";
import { Check, Database } from "lucide-react";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import { cloneS3Settings } from "@/lib/admin-settings-defaults";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import type { AdminS3Settings } from "@/lib/api";
import type { Translations } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";

interface S3SettingsPanelProps {
  initialSettings: AdminS3Settings | null;
  t: Translations["admin_s3"];
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function configuredLabel(value: boolean, t: Translations["admin_s3"]): string {
  return value ? t.configured_yes : t.configured_no;
}

function statusLabel(status: string, t: Translations["admin_s3"]): string {
  if (status === "ready") return t.status_ready;
  if (status === "incomplete") return t.status_incomplete;
  if (status === "disabled") return t.status_disabled;
  return t.status_unknown;
}

export function S3SettingsPanel({ initialSettings, t }: S3SettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneS3Settings(initialSettings));
  const [accessTouched, setAccessTouched] = useState(false);
  const [secretTouched, setSecretTouched] = useState(false);
  const [backupPasswordTouched, setBackupPasswordTouched] = useState(false);
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(initialSettings ? null : t.fetch_error);
  const formRef = useRef<HTMLFormElement>(null);

  function clearSecret(name: "access_key" | "secret_key" | "backup_password") {
    const input = formRef.current?.elements.namedItem(name);
    if (input instanceof HTMLInputElement) input.value = "";
    if (name === "access_key") setAccessTouched(true);
    if (name === "secret_key") setSecretTouched(true);
    if (name === "backup_password") setBackupPasswordTouched(true);
    setSaved(false);
    setError(null);
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setSaved(false);
    setError(null);
    const form = event.currentTarget;
    const formData = new FormData(form);
    const payload: Record<string, unknown> = {
      enabled: settings.enabled,
      url: (settings.url ?? "").trim() || null,
      bucket: (settings.bucket ?? "").trim() || null,
      bucket_dir: settings.bucket_dir,
      region: settings.region,
    };
    addTouchedWriteOnlyField(payload, "access_key", String(formData.get("access_key") ?? ""), accessTouched);
    addTouchedWriteOnlyField(payload, "secret_key", String(formData.get("secret_key") ?? ""), secretTouched);
    addTouchedWriteOnlyField(payload, "backup_password", String(formData.get("backup_password") ?? ""), backupPasswordTouched);

    try {
      const response = await fetch("/api/cabinet/admin/settings/s3", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.save_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.conflict_error,
          unavailable: t.unavailable_error,
          details: { invalid_s3_url: t.invalid_url_error },
        }));
        return;
      }
      setSettings(cloneS3Settings(stripWriteOnlyFields(body) as AdminS3Settings));
      setSaved(true);
    } catch {
      setError(t.unavailable_error);
    } finally {
      form.reset();
      setAccessTouched(false);
      setSecretTouched(false);
      setBackupPasswordTouched(false);
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Database size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{t.description}</p>
          </div>
        </div>

        <form ref={formRef} onSubmit={(event) => void save(event)} className="space-y-4">
          <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5">
            <div>
              <div className="text-sm font-medium">{t.enabled_label}</div>
              <div className="mt-1 text-xs text-muted-foreground">{t.enabled_hint}</div>
            </div>
            <Switch checked={settings.enabled} onCheckedChange={(enabled) => { setSettings((current) => ({ ...current, enabled })); setSaved(false); }} disabled={pending} ariaLabel={t.enabled_label} />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="s3-url" className="text-xs text-muted-foreground block mb-1.5">{t.url_label}</label>
              <input id="s3-url" value={settings.url ?? ""} onChange={(event) => setSettings((current) => ({ ...current, url: event.target.value }))} placeholder="https://s3.example.com" disabled={pending} className={inputClass()} />
            </div>
            <div>
              <label htmlFor="s3-bucket" className="text-xs text-muted-foreground block mb-1.5">{t.bucket_label}</label>
              <input id="s3-bucket" value={settings.bucket ?? ""} onChange={(event) => setSettings((current) => ({ ...current, bucket: event.target.value }))} placeholder="ttxvpn-backup" disabled={pending} className={inputClass()} />
            </div>
            <div>
              <label htmlFor="s3-bucket-dir" className="text-xs text-muted-foreground block mb-1.5">{t.bucket_dir_label}</label>
              <input id="s3-bucket-dir" value={settings.bucket_dir} onChange={(event) => setSettings((current) => ({ ...current, bucket_dir: event.target.value }))} disabled={pending} className={inputClass()} />
            </div>
            <div>
              <label htmlFor="s3-region" className="text-xs text-muted-foreground block mb-1.5">{t.region_label}</label>
              <input id="s3-region" value={settings.region} onChange={(event) => setSettings((current) => ({ ...current, region: event.target.value }))} disabled={pending} className={inputClass()} />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="rounded-lg border border-border bg-background/40 p-3">
              <div className="text-xs text-muted-foreground mb-1">{t.access_configured_label}</div>
              <div className="text-sm">{configuredLabel(settings.access_configured, t)}</div>
            </div>
            <div className="rounded-lg border border-border bg-background/40 p-3">
              <div className="text-xs text-muted-foreground mb-1">{t.secret_configured_label}</div>
              <div className="text-sm">{configuredLabel(settings.secret_configured, t)}</div>
            </div>
            <div className="rounded-lg border border-border bg-background/40 p-3">
              <div className="text-xs text-muted-foreground mb-1">{t.backup_password_configured_label}</div>
              <div className="text-sm">{configuredLabel(settings.backup_password_configured, t)}</div>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-background/40 p-4 space-y-4">
            <div>
              <h3 className="text-sm font-semibold">{t.credentials_heading}</h3>
              <p className="mt-1 text-xs text-muted-foreground">{t.secret_write_only_hint}</p>
            </div>
            <SecretField name="access_key" label={t.access_key_label} placeholder={settings.access_configured ? t.secret_replace_placeholder : t.secret_unset_placeholder} onTouched={() => setAccessTouched(true)} onClear={() => clearSecret("access_key")} disabled={pending} t={t} />
            <SecretField name="secret_key" label={t.secret_key_label} placeholder={settings.secret_configured ? t.secret_replace_placeholder : t.secret_unset_placeholder} onTouched={() => setSecretTouched(true)} onClear={() => clearSecret("secret_key")} disabled={pending} t={t} />
            <SecretField name="backup_password" label={t.backup_password_label} placeholder={settings.backup_password_configured ? t.secret_replace_placeholder : t.secret_unset_placeholder} onTouched={() => setBackupPasswordTouched(true)} onClear={() => clearSecret("backup_password")} disabled={pending} t={t} />
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={pending}>{pending ? t.saving : t.save_button}</Button>
            <Badge variant={settings.status === "ready" ? "default" : settings.status === "disabled" ? "muted" : "accent"}>
              {t.status_label}: {statusLabel(settings.status, t)}
            </Badge>
            {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.saved_notice}</span>}
          </div>
          {error && <p className="text-sm text-accent-bright">{error}</p>}
        </form>
      </Card>
    </div>
  );
}

interface SecretFieldProps {
  name: "access_key" | "secret_key" | "backup_password";
  label: string;
  placeholder: string;
  onTouched: () => void;
  onClear: () => void;
  disabled: boolean;
  t: Translations["admin_s3"];
}

function SecretField({ name, label, placeholder, onTouched, onClear, disabled, t }: SecretFieldProps) {
  return (
    <div>
      <label htmlFor={`s3-${name}`} className="text-xs text-muted-foreground block mb-1.5">{label}</label>
      <div className="flex items-stretch gap-2">
        <input id={`s3-${name}`} name={name} type="password" autoComplete="new-password" placeholder={placeholder} onChange={onTouched} disabled={disabled} className={inputClass()} />
        <Button type="button" variant="secondary" size="sm" onClick={onClear} disabled={disabled}>{t.clear_secret_button}</Button>
      </div>
    </div>
  );
}
