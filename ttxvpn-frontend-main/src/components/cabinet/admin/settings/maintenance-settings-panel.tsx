"use client";

import { useState } from "react";
import { AlertTriangle, Check, Wrench } from "lucide-react";
import { cloneMaintenanceSettings } from "@/lib/admin-settings-defaults";
import type { AdminMaintenanceMode, AdminMaintenanceSettings } from "@/lib/api";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { ASSETS } from "@/lib/assets";

interface MaintenanceSettingsPanelProps {
  initialSettings: AdminMaintenanceSettings | null;
  t: Translations["admin_settings"];
}

const MODES: AdminMaintenanceMode[] = ["off", "manual", "automatic"];
const MESSAGE_LOCALES = ["ru", "en"] as const;
type MaintenanceMessageLocale = (typeof MESSAGE_LOCALES)[number];
const MESSAGE_LOCALE_ICON: Record<MaintenanceMessageLocale, string> = {
  ru: ASSETS.langRussian,
  en: ASSETS.langUsa,
};

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function toLocalDateTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const offset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}

function toIsoDateTime(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

export function MaintenanceSettingsPanel({ initialSettings, t }: MaintenanceSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneMaintenanceSettings(initialSettings));
  const [endsAtInput, setEndsAtInput] = useState(() => toLocalDateTime(initialSettings?.ends_at ?? null));
  const [messageLocale, setMessageLocale] = useState<MaintenanceMessageLocale>("ru");
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const panelT = t.maintenance;

  function update<K extends keyof AdminMaintenanceSettings>(key: K, value: AdminMaintenanceSettings[K]) {
    setSettings((current) => ({ ...current, [key]: value }));
    setSaved(false);
    setError(null);
  }

  async function save() {
    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/settings/maintenance", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...settings, ends_at: toIsoDateTime(endsAtInput) }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
      const updated = body as AdminMaintenanceSettings;
      setSettings(cloneMaintenanceSettings(updated));
      setEndsAtInput(toLocalDateTime(updated.ends_at));
      setSaved(true);
    } catch {
      setError(t.common.save_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Wrench size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{panelT.description}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 items-end sm:grid-cols-2 gap-4">
          <div className="min-w-0">
            <label htmlFor="maintenance-mode" className="text-sm text-muted-foreground block mb-1.5">
              {panelT.mode_label}
            </label>
            <select
              id="maintenance-mode"
              value={settings.mode}
              onChange={(event) => {
                const mode = event.target.value as AdminMaintenanceMode;
                setSettings((current) => ({ ...current, mode, enabled: mode === "off" ? false : current.enabled }));
                setSaved(false);
                setError(null);
              }}
              disabled={pending}
              className={`${inputClass()} h-10`}
            >
              {MODES.map((mode) => <option key={mode} value={mode}>{panelT[`mode_${mode}` as keyof typeof panelT] as string}</option>)}
            </select>
          </div>
          <div className="flex h-10 items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-sm">
            <span>{panelT.enabled_label}</span>
            <Switch
              checked={settings.enabled}
              onCheckedChange={(checked) => update("enabled", checked)}
              disabled={pending || settings.mode === "off"}
              ariaLabel={panelT.enabled_label}
            />
          </div>
        </div>

        <div className="mt-4 rounded-lg border border-border bg-background/40 p-3 text-xs text-muted-foreground">
          <div className="flex items-center gap-2">
            <AlertTriangle size={14} className="text-amber-500 shrink-0" />
            {settings.mode === "automatic" ? panelT.automatic_hint : settings.mode === "manual" ? panelT.manual_hint : panelT.off_hint}
          </div>
          <p className="mt-2 pl-6">{panelT.admin_access_hint}</p>
        </div>
      </Card>

      <Card>
        <h3 className="text-base font-semibold mb-4">{panelT.message_heading}</h3>
        <div className="max-w-sm">
          <label htmlFor="maintenance-message-locale" className="text-sm text-muted-foreground block mb-1.5">
            {panelT.message_language_label}
          </label>
          <div className="relative">
            <img
              src={MESSAGE_LOCALE_ICON[messageLocale]}
              alt=""
              aria-hidden="true"
              width={20}
              height={20}
              className="pointer-events-none absolute left-3 top-1/2 z-10 h-5 w-5 -translate-y-1/2 object-contain"
            />
            <select
              id="maintenance-message-locale"
              value={messageLocale}
              onChange={(event) => setMessageLocale(event.target.value as MaintenanceMessageLocale)}
              disabled={pending}
              className={`${inputClass()} h-10 pl-10`}
            >
              <option value="ru">{panelT.message_language_ru}</option>
              <option value="en">{panelT.message_language_en}</option>
            </select>
          </div>
        </div>
        <div className="mt-4">
          <label htmlFor={`maintenance-message-${messageLocale}`} className="text-sm text-muted-foreground block mb-1.5">
            {messageLocale === "ru" ? panelT.message_ru_label : panelT.message_en_label}
          </label>
          <textarea
            id={`maintenance-message-${messageLocale}`}
            value={messageLocale === "ru" ? settings.message_ru : settings.message_en}
            onChange={(event) => update(messageLocale === "ru" ? "message_ru" : "message_en", event.target.value)}
            rows={5}
            disabled={pending}
            className={`${inputClass()} resize-y`}
          />
        </div>
        <div className="mt-4 max-w-sm">
          <label htmlFor="maintenance-ends-at" className="text-sm text-muted-foreground block mb-1.5">
            {panelT.ends_at_label}
          </label>
          <input
            id="maintenance-ends-at"
            type="datetime-local"
            value={endsAtInput}
            onChange={(event) => {
              setEndsAtInput(event.target.value);
              setSaved(false);
              setError(null);
            }}
            disabled={pending || settings.mode === "automatic"}
            className={inputClass()}
          />
          <p className="text-xs text-muted-foreground mt-1">{panelT.ends_at_hint}</p>
        </div>
      </Card>

      <div className="flex items-center gap-3">
        <Button type="button" onClick={() => void save()} disabled={pending}>
          {pending ? t.common.saving : t.common.save_button}
        </Button>
        {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.common.saved_notice}</span>}
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </div>
    </div>
  );
}
