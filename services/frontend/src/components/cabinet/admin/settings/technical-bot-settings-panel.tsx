"use client";

import { useEffect, useRef, useState } from "react";
import { Bot, Check } from "lucide-react";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import { cloneTelegramSettings } from "@/lib/admin-settings-defaults";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import type { AdminTelegramSettings } from "@/lib/api";
import type { Translations } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

interface TechnicalBotSettingsPanelProps {
  active: boolean;
  initialSettings: AdminTelegramSettings | null;
  t: Translations["admin_settings"]["notifications"];
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function statusLabel(
  status: string,
  t: Translations["admin_settings"]["notifications"],
): string {
  if (status === "cloud_api") return t.status_cloud_api;
  if (status === "custom_api") return t.status_custom_api;
  if (status === "unconfigured") return t.status_unconfigured;
  return t.status_unknown;
}

export function TechnicalBotSettingsPanel({ active, initialSettings, t }: TechnicalBotSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneTelegramSettings(initialSettings));
  const [tokenTouched, setTokenTouched] = useState(false);
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(initialSettings ? null : t.technical_bot_fetch_error);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (!active) {
      formRef.current?.reset();
      setTokenTouched(false);
    }
  }, [active]);

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setPending(true);
    setSaved(false);
    setError(null);
    const payload: Record<string, unknown> = {};
    const formValue = new FormData(form).get("technical_bot_token");
    addTouchedWriteOnlyField(
      payload,
      "technical_bot_token",
      typeof formValue === "string" ? formValue : "",
      tokenTouched,
    );

    try {
      const response = await fetch("/api/cabinet/admin/settings/telegram", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.technical_bot_save_error,
          validation: t.technical_bot_validation_error,
          notFound: t.technical_bot_not_found_error,
          conflict: t.technical_bot_conflict_error,
          unavailable: t.technical_bot_unavailable_error,
        }));
        return;
      }
      setSettings(cloneTelegramSettings(stripWriteOnlyFields(body) as AdminTelegramSettings));
      setSaved(true);
    } catch {
      setError(t.technical_bot_unavailable_error);
    } finally {
      form.reset();
      setTokenTouched(false);
      setPending(false);
    }
  }

  function clearToken() {
    formRef.current?.reset();
    setTokenTouched(true);
    setSaved(false);
    setError(null);
  }

  const username = settings.technical_bot_username?.trim().replace(/^@+/, "");
  const statusVariant = settings.status === "unconfigured" ? "accent" : "default";
  const statusClass = settings.technical_bot_configured
    ? "border-green-500/30 bg-green-500/10 text-green-500"
    : "border-accent-bright/30 bg-accent-bright/10 text-accent-bright";
  const customApiClass = settings.custom_bot_api_enabled
    ? "border-green-500/30 bg-green-500/10 text-green-500"
    : "border-accent-bright/30 bg-accent-bright/10 text-accent-bright";

  return (
    <Card>
      <div className="flex items-start gap-3 mb-5">
        <Bot size={20} className="mt-0.5 text-accent-bright shrink-0" />
        <div>
          <h2 className="text-base font-semibold">{t.technical_bot_heading}</h2>
          <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{t.technical_bot_description}</p>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 mb-5">
        <div className="rounded-lg border border-border bg-background/40 p-3">
          <div className="text-xs text-muted-foreground mb-1">{t.technical_bot_heading}</div>
          <Badge variant="default" className={statusClass}>
            {settings.technical_bot_configured ? t.technical_bot_active : t.technical_bot_inactive}
          </Badge>
        </div>
        <div className="rounded-lg border border-border bg-background/40 p-3">
          <div className="text-xs text-muted-foreground mb-1">{t.technical_bot_status_label}</div>
          <Badge variant={statusVariant}>{statusLabel(settings.status, t)}</Badge>
        </div>
        <div className="rounded-lg border border-border bg-background/40 p-3">
          <div className="text-xs text-muted-foreground mb-1">{t.custom_bot_api_label}</div>
          <Badge variant="default" className={customApiClass}>
            {settings.custom_bot_api_enabled ? t.custom_bot_api_enabled : t.custom_bot_api_disabled}
          </Badge>
        </div>
      </div>

      <div role="note" className="mb-5 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs">
        <p className="text-foreground">{t.technical_bot_service_chat_notice}</p>
        <p className="mt-1 text-muted-foreground">
          {username ? t.technical_bot_add_to_chats.replace("{username}", `@${username}`) : t.technical_bot_add_without_username}
        </p>
      </div>

      <form ref={formRef} onSubmit={(event) => void save(event)} className="space-y-3">
        <div>
          <label htmlFor="technical-bot-token" className="text-xs text-muted-foreground block mb-1.5">
            {t.technical_bot_token_label}
          </label>
          <input
            id="technical-bot-token"
            name="technical_bot_token"
            type="password"
            autoComplete="new-password"
            placeholder={settings.technical_bot_configured ? t.secret_replace_placeholder : t.secret_unset_placeholder}
            onChange={() => setTokenTouched(true)}
            disabled={pending}
            className={inputClass()}
          />
          <p className="mt-1 text-xs text-muted-foreground">{t.secret_write_only_hint}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={pending}>{pending ? t.saving : t.save_button}</Button>
          <Button type="button" variant="secondary" onClick={clearToken} disabled={pending || !settings.technical_bot_configured}>
            {t.clear_secret_button}
          </Button>
          {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.saved_notice}</span>}
        </div>
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </form>
    </Card>
  );
}
