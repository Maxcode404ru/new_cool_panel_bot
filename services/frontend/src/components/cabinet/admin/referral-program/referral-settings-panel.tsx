"use client";

import { useState } from "react";
import { Check, UsersRound } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import { parseDecimalInRange, parseIntegerInRange } from "@/lib/admin-commerce-settings";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import type { AdminReferralSettings } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface ReferralSettingsPanelProps {
  initialSettings: AdminReferralSettings | null;
  lang: Locale;
  t: Translations["admin_referral_program"];
}

type ReferralSettingsField = Exclude<keyof AdminReferralSettings, "updated_at">;

interface ReferralSettingsDraft {
  cashback_percent: string;
  bonus_min_topup: string;
  referrer_bonus: string;
  referred_bonus: string;
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function draftFromSettings(settings: AdminReferralSettings | null): ReferralSettingsDraft {
  return {
    cashback_percent: String(settings?.cashback_percent ?? ""),
    bonus_min_topup: String(settings?.bonus_min_topup ?? ""),
    referrer_bonus: String(settings?.referrer_bonus ?? ""),
    referred_bonus: String(settings?.referred_bonus ?? ""),
  };
}

export function ReferralSettingsPanel({ initialSettings, lang, t }: ReferralSettingsPanelProps) {
  const [settings, setSettings] = useState<AdminReferralSettings | null>(initialSettings);
  const [draft, setDraft] = useState(() => draftFromSettings(initialSettings));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(initialSettings ? null : t.fetch_error);

  function updateField(field: ReferralSettingsField, value: string) {
    setDraft((current) => ({ ...current, [field]: value }));
    setSaved(false);
    setError(null);
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = {
      cashback_percent: parseDecimalInRange(draft.cashback_percent, 0, 100, 2),
      bonus_min_topup: parseIntegerInRange(draft.bonus_min_topup, 0, 2147483647),
      referrer_bonus: parseIntegerInRange(draft.referrer_bonus, 0, 2147483647),
      referred_bonus: parseIntegerInRange(draft.referred_bonus, 0, 2147483647),
    };

    if (Object.values(values).some((value) => value === null)) {
      setError(t.validation_error);
      return;
    }

    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/settings/referral", {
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
        }));
        return;
      }
      const updated = body as unknown as AdminReferralSettings;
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
          <UsersRound size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{t.description}</p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <NumberField
            id="referral-cashback-percent"
            label={t.cashback_percent_label}
            hint={t.cashback_percent_hint}
            value={draft.cashback_percent}
            onChange={(value) => updateField("cashback_percent", value)}
            min={0}
            max={100}
            step={0.01}
            unit="%"
            disabled={pending}
          />
          <NumberField
            id="referral-bonus-min-topup"
            label={t.bonus_min_topup_label}
            hint={t.bonus_min_topup_hint}
            value={draft.bonus_min_topup}
            onChange={(value) => updateField("bonus_min_topup", value)}
            min={0}
            max={2147483647}
            step={1}
            unit="₽"
            disabled={pending}
          />
          <NumberField
            id="referral-referrer-bonus"
            label={t.referrer_bonus_label}
            hint={t.referrer_bonus_hint}
            value={draft.referrer_bonus}
            onChange={(value) => updateField("referrer_bonus", value)}
            min={0}
            max={2147483647}
            step={1}
            unit="₽"
            disabled={pending}
          />
          <NumberField
            id="referral-referred-bonus"
            label={t.referred_bonus_label}
            hint={t.referred_bonus_hint}
            value={draft.referred_bonus}
            onChange={(value) => updateField("referred_bonus", value)}
            min={0}
            max={2147483647}
            step={1}
            unit="₽"
            disabled={pending}
          />
        </div>

        <p className="mt-4 rounded-lg border border-border bg-background/40 p-3 text-xs text-muted-foreground">{t.immediate_effect_hint}</p>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Can permission="admin.marketing.referral.manage">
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
  step: number;
  unit: string;
  disabled: boolean;
}

function NumberField({ id, label, hint, value, onChange, min, max, step, unit, disabled }: NumberFieldProps) {
  return (
    <div>
      <label htmlFor={id} className="text-sm text-muted-foreground block mb-1.5">{label}</label>
      <div className="flex items-center gap-2">
        <input
          id={id}
          type="number"
          inputMode={step === 1 ? "numeric" : "decimal"}
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled}
          className={inputClass()}
        />
        <span className="text-sm text-muted-foreground">{unit}</span>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">{hint}</p>
    </div>
  );
}
