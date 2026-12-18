"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ShieldCheck } from "lucide-react";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import { cloneTurnstileSettings } from "@/lib/admin-settings-defaults";
import type { AdminTurnstileSettings, AdminTurnstileSettingsUpdate } from "@/lib/api";
import type { TurnstileMode, TurnstileScope } from "@/lib/turnstile";
import type { Translations } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";

interface TurnstileSettingsPanelProps {
  initialSettings: AdminTurnstileSettings | null;
  t: Translations["admin_settings"];
}

const MODES: TurnstileMode[] = ["disabled", "on_rate_limit", "always"];
const SCOPES: TurnstileScope[] = ["user_interface", "global"];

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

export function TurnstileSettingsPanel({ initialSettings, t }: TurnstileSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneTurnstileSettings(initialSettings));
  const [cooldownInput, setCooldownInput] = useState(() => String(initialSettings?.cooldown_minutes ?? 10));
  const [secretTouched, setSecretTouched] = useState(false);
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(initialSettings ? null : t.turnstile.fetch_error);
  const formRef = useRef<HTMLFormElement>(null);
  const panelT = t.turnstile;

  useEffect(() => {
    if (!initialSettings) return;
    setSettings(cloneTurnstileSettings(initialSettings));
    setCooldownInput(String(initialSettings.cooldown_minutes));
  }, [initialSettings]);

  function update<K extends keyof AdminTurnstileSettings>(key: K, value: AdminTurnstileSettings[K]) {
    setSettings((current) => ({ ...current, [key]: value }));
    setSaved(false);
    setError(null);
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cooldown = Number(cooldownInput);
    if (!Number.isInteger(cooldown) || cooldown < 1 || cooldown > 1440) {
      setError(panelT.validation_error);
      return;
    }

    setPending(true);
    setSaved(false);
    setError(null);
    const payload: AdminTurnstileSettingsUpdate = {
      mode: settings.mode,
      scope: settings.scope,
      cooldown_minutes: cooldown,
      site_key: settings.site_key,
      telegram_mini_app_enabled: settings.telegram_mini_app_enabled,
    };
    const secretValue = new FormData(event.currentTarget).get("turnstile-secret-key");
    addTouchedWriteOnlyField(
      payload as Record<string, unknown>,
      "secret_key",
      typeof secretValue === "string" ? secretValue : "",
      secretTouched,
    );

    try {
      const response = await fetch("/api/cabinet/admin/settings/turnstile", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
      const updated = cloneTurnstileSettings(stripWriteOnlyFields(body) as AdminTurnstileSettings);
      setSettings(updated);
      setCooldownInput(String(updated.cooldown_minutes));
      setSaved(true);
    } catch {
      setError(panelT.save_error);
    } finally {
      formRef.current?.reset();
      setSecretTouched(false);
      setPending(false);
    }
  }

  function clearSecret() {
    const input = formRef.current?.elements.namedItem("turnstile-secret-key");
    if (input instanceof HTMLInputElement) input.value = "";
    setSecretTouched(true);
    setSaved(false);
    setError(null);
  }

  const statusClass = settings.status === "ready"
    ? "border-green-500/30 bg-green-500/10 text-green-500"
    : settings.status === "incomplete"
      ? "border-amber-500/30 bg-amber-500/10 text-amber-500"
      : "border-border bg-muted text-muted-foreground";

  return (
    <form ref={formRef} onSubmit={(event) => void save(event)} className="space-y-4">
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <ShieldCheck size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{panelT.description}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="turnstile-mode" className="text-sm text-muted-foreground block mb-1.5">{panelT.mode_label}</label>
            <select
              id="turnstile-mode"
              value={settings.mode}
              onChange={(event) => update("mode", event.target.value as TurnstileMode)}
              disabled={pending}
              className={`${inputClass()} h-10`}
            >
              {MODES.map((mode) => <option key={mode} value={mode}>{panelT[`mode_${mode}` as keyof typeof panelT] as string}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="turnstile-scope" className="text-sm text-muted-foreground block mb-1.5">{panelT.scope_label}</label>
            <select
              id="turnstile-scope"
              value={settings.scope}
              onChange={(event) => update("scope", event.target.value as TurnstileScope)}
              disabled={pending}
              className={`${inputClass()} h-10`}
            >
              {SCOPES.map((scope) => <option key={scope} value={scope}>{panelT[`scope_${scope}` as keyof typeof panelT] as string}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="turnstile-cooldown" className="text-sm text-muted-foreground block mb-1.5">{panelT.cooldown_label}</label>
            <input
              id="turnstile-cooldown"
              type="number"
              min={1}
              max={1440}
              step={1}
              value={cooldownInput}
              onChange={(event) => {
                setCooldownInput(event.target.value);
                setSaved(false);
                setError(null);
              }}
              disabled={pending}
              className={inputClass()}
            />
            <p className="mt-1 text-xs text-muted-foreground">{panelT.cooldown_hint}</p>
          </div>
          <div>
            <span className="text-sm text-muted-foreground block mb-1.5">{panelT.status_label}</span>
            <Badge variant="default" className={statusClass}>{panelT[`status_${settings.status}` as keyof typeof panelT] as string}</Badge>
          </div>
        </div>

        <div className="mt-4 flex items-start justify-between gap-4 rounded-lg border border-border bg-background/40 px-4 py-3">
          <div>
            <p className="text-sm font-medium">{panelT.telegram_mini_app_label}</p>
            <p className="mt-1 text-xs text-muted-foreground">{panelT.telegram_mini_app_hint}</p>
          </div>
          <Switch
            checked={settings.telegram_mini_app_enabled}
            onCheckedChange={(enabled) => update("telegram_mini_app_enabled", enabled)}
            disabled={pending}
            ariaLabel={panelT.telegram_mini_app_label}
          />
        </div>
      </Card>

      <Card>
        <h3 className="text-base font-semibold mb-4">{panelT.credentials_heading}</h3>
        <div className="space-y-4">
          <div>
            <label htmlFor="turnstile-site-key" className="text-sm text-muted-foreground block mb-1.5">{panelT.site_key_label}</label>
            <input
              id="turnstile-site-key"
              value={settings.site_key ?? ""}
              onChange={(event) => update("site_key", event.target.value || null)}
              placeholder={panelT.site_key_placeholder}
              disabled={pending}
              className={inputClass()}
            />
          </div>
          <div>
            <label htmlFor="turnstile-secret-key" className="text-sm text-muted-foreground block mb-1.5">{panelT.secret_key_label}</label>
            <input
              id="turnstile-secret-key"
              name="turnstile-secret-key"
              type="password"
              autoComplete="new-password"
              placeholder={settings.secret_key_configured ? panelT.secret_replace_placeholder : panelT.secret_unset_placeholder}
              onChange={() => setSecretTouched(true)}
              disabled={pending}
              className={inputClass()}
            />
            <p className="mt-1 text-xs text-muted-foreground">{panelT.secret_write_only_hint}</p>
          </div>
          <div className="flex items-center gap-3 text-xs">
            <span className="text-muted-foreground">{panelT.secret_configured_label}:</span>
            <Badge variant="default" className={settings.secret_key_configured ? "border-green-500/30 bg-green-500/10 text-green-500" : "border-accent-bright/30 bg-accent-bright/10 text-accent-bright"}>
              {settings.secret_key_configured ? panelT.configured_yes : panelT.configured_no}
            </Badge>
          </div>
        </div>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={pending}>{pending ? t.common.saving : t.common.save_button}</Button>
        <Button type="button" variant="secondary" onClick={clearSecret} disabled={pending || !settings.secret_key_configured}>
          {panelT.clear_secret_button}
        </Button>
        {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.common.saved_notice}</span>}
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </div>
    </form>
  );
}
