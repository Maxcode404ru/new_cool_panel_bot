"use client";

import { useState } from "react";
import { Check, SlidersHorizontal } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import { parseIntegerInRange } from "@/lib/admin-commerce-settings";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import type { AdminPaymentSettings } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface PaymentSettingsPanelProps {
  initialSettings: AdminPaymentSettings | null;
  lang: Locale;
  t: Translations["admin_payment_settings"];
}

type PaymentSettingsField = Exclude<keyof AdminPaymentSettings, "updated_at">;

interface PaymentSettingsDraft {
  webhook_base_url: string;
  check_interval_minutes: string;
  check_max_hours: string;
  check_cooldown_seconds: string;
  recreate_cooldown_seconds: string;
  balance_topup_max_amount: string;
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function draftFromSettings(settings: AdminPaymentSettings | null): PaymentSettingsDraft {
  return {
    webhook_base_url: settings?.webhook_base_url ?? "",
    check_interval_minutes: String(settings?.check_interval_minutes ?? ""),
    check_max_hours: String(settings?.check_max_hours ?? ""),
    check_cooldown_seconds: String(settings?.check_cooldown_seconds ?? ""),
    recreate_cooldown_seconds: String(settings?.recreate_cooldown_seconds ?? ""),
    balance_topup_max_amount: String(settings?.balance_topup_max_amount ?? ""),
  };
}

export function PaymentSettingsPanel({ initialSettings, lang, t }: PaymentSettingsPanelProps) {
  const [settings, setSettings] = useState<AdminPaymentSettings | null>(initialSettings);
  const [draft, setDraft] = useState(() => draftFromSettings(initialSettings));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(initialSettings ? null : t.fetch_error);

  function updateField(field: PaymentSettingsField, value: string) {
    setDraft((current) => ({ ...current, [field]: value }));
    setSaved(false);
    setError(null);
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = {
      webhook_base_url: draft.webhook_base_url.trim(),
      check_interval_minutes: parseIntegerInRange(draft.check_interval_minutes, 1, 1440),
      check_max_hours: parseIntegerInRange(draft.check_max_hours, 1, 720),
      check_cooldown_seconds: parseIntegerInRange(draft.check_cooldown_seconds, 0, 86400),
      recreate_cooldown_seconds: parseIntegerInRange(draft.recreate_cooldown_seconds, 0, 86400),
      balance_topup_max_amount: parseIntegerInRange(draft.balance_topup_max_amount, 1, 2147483647),
    };

    if (!values.webhook_base_url || Object.values(values).some((value) => value === null)) {
      setError(t.validation_error);
      return;
    }

    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/settings/payments", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      const body = await response.json().catch(() => null) as { detail?: unknown; error?: unknown } | null;
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.save_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.conflict_error,
          unavailable: t.unavailable_error,
          details: {
            invalid_payment_webhook_base_url: t.invalid_webhook_url_error,
          },
        }));
        return;
      }
      const updated = body as unknown as AdminPaymentSettings;
      setSettings(updated);
      setDraft(draftFromSettings(updated));
      setSaved(true);
    } catch {
      setError(t.unavailable_error);
    } finally {
      setPending(false);
    }
  }

  if (!settings) {
    return (
      <Card>
        <p className="text-sm text-muted-foreground">{t.fetch_error}</p>
      </Card>
    );
  }

  return (
    <form onSubmit={(event) => void save(event)} className="space-y-4">
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <SlidersHorizontal size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{t.description}</p>
          </div>
        </div>

        <div className="space-y-4">
          <div>
            <label htmlFor="payment-webhook-base-url" className="text-sm text-muted-foreground block mb-1.5">
              {t.webhook_base_url_label}
            </label>
            <input
              id="payment-webhook-base-url"
              type="url"
              value={draft.webhook_base_url}
              onChange={(event) => updateField("webhook_base_url", event.target.value)}
              disabled={pending}
              className={inputClass()}
            />
            <p className="mt-1 text-xs text-muted-foreground">{t.webhook_base_url_hint}</p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <NumberField
              id="payment-check-interval"
              label={t.check_interval_minutes_label}
              hint={t.check_interval_minutes_hint}
              value={draft.check_interval_minutes}
              onChange={(value) => updateField("check_interval_minutes", value)}
              min={1}
              max={1440}
              disabled={pending}
            />
            <NumberField
              id="payment-check-max-age"
              label={t.check_max_hours_label}
              hint={t.check_max_hours_hint}
              value={draft.check_max_hours}
              onChange={(value) => updateField("check_max_hours", value)}
              min={1}
              max={720}
              disabled={pending}
            />
            <NumberField
              id="payment-check-cooldown"
              label={t.check_cooldown_seconds_label}
              hint={t.check_cooldown_seconds_hint}
              value={draft.check_cooldown_seconds}
              onChange={(value) => updateField("check_cooldown_seconds", value)}
              min={0}
              max={86400}
              disabled={pending}
            />
            <NumberField
              id="payment-recreate-cooldown"
              label={t.recreate_cooldown_seconds_label}
              hint={t.recreate_cooldown_seconds_hint}
              value={draft.recreate_cooldown_seconds}
              onChange={(value) => updateField("recreate_cooldown_seconds", value)}
              min={0}
              max={86400}
              disabled={pending}
            />
            <NumberField
              id="payment-topup-max-amount"
              label={t.balance_topup_max_amount_label}
              hint={t.balance_topup_max_amount_hint}
              value={draft.balance_topup_max_amount}
              onChange={(value) => updateField("balance_topup_max_amount", value)}
              min={1}
              max={2147483647}
              disabled={pending}
            />
          </div>
        </div>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Can permission="admin.commerce.payment_settings.manage">
          <Button type="submit" disabled={pending}>{pending ? t.saving : t.save_button}</Button>
        </Can>
        {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.saved_notice}</span>}
        {settings.updated_at && <span className="text-xs text-muted-foreground">{t.updated_at_label}: {formatDateTime(settings.updated_at, lang)}</span>}
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </div>
    </form>
  );
}

interface NumberFieldProps {
  id: string;
  label: string;
  hint: string;
  value: string;
  onChange: (value: string) => void;
  min: number;
  max: number;
  disabled: boolean;
}

function NumberField({ id, label, hint, value, onChange, min, max, disabled }: NumberFieldProps) {
  return (
    <div>
      <label htmlFor={id} className="text-sm text-muted-foreground block mb-1.5">{label}</label>
      <input
        id={id}
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        step={1}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        className={inputClass()}
      />
      <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
    </div>
  );
}
