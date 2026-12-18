"use client";

import { useEffect, useState } from "react";
import { Check, UsersRound } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import { parseDecimalInRange, parseIntegerInRange } from "@/lib/admin-commerce-settings";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import type {
  AdminUserReferralOverrides,
  AdminUserReferralSettings,
} from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface ReferralSettingsCardProps {
  userId: number;
  initialSettings: AdminUserReferralSettings | null;
  lang: Locale;
  t: Translations["admin_users"];
}

type ReferralField = keyof AdminUserReferralOverrides;

const REFERRAL_FIELDS: ReferralField[] = [
  "cashback_percent",
  "bonus_min_topup",
  "referrer_bonus",
  "referred_bonus",
];

interface ReferralDraft {
  cashback_percent: string;
  bonus_min_topup: string;
  referrer_bonus: string;
  referred_bonus: string;
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function draftFromSettings(settings: AdminUserReferralSettings | null): ReferralDraft {
  return {
    cashback_percent: settings?.overrides.cashback_percent === null || settings?.overrides.cashback_percent === undefined
      ? ""
      : String(settings.overrides.cashback_percent),
    bonus_min_topup: settings?.overrides.bonus_min_topup === null || settings?.overrides.bonus_min_topup === undefined
      ? ""
      : String(settings.overrides.bonus_min_topup),
    referrer_bonus: settings?.overrides.referrer_bonus === null || settings?.overrides.referrer_bonus === undefined
      ? ""
      : String(settings.overrides.referrer_bonus),
    referred_bonus: settings?.overrides.referred_bonus === null || settings?.overrides.referred_bonus === undefined
      ? ""
      : String(settings.overrides.referred_bonus),
  };
}

function fieldLabel(field: ReferralField, t: Translations["admin_users"]): string {
  return t[`referral_${field}_label` as keyof Translations["admin_users"]] as string;
}

function fieldHint(field: ReferralField, t: Translations["admin_users"]): string {
  return t[`referral_${field}_hint` as keyof Translations["admin_users"]] as string;
}

function formatEffective(field: ReferralField, value: number): string {
  return field === "cashback_percent" ? `${value.toFixed(2)}%` : `${value} ₽`;
}

function parseFieldValue(field: ReferralField, raw: string): { value: number | null; error: boolean } {
  if (!raw.trim()) return { value: null, error: false };
  const value = field === "cashback_percent"
    ? parseDecimalInRange(raw, 0, 100, 2)
    : parseIntegerInRange(raw, 0, 2147483647);
  return { value, error: value === null };
}

export function ReferralSettingsCard({ userId, initialSettings, lang, t }: ReferralSettingsCardProps) {
  const [settings, setSettings] = useState<AdminUserReferralSettings | null>(initialSettings);
  const [draft, setDraft] = useState(() => draftFromSettings(initialSettings));
  const [pending, setPending] = useState<ReferralField | null>(null);
  const [saved, setSaved] = useState<ReferralField | null>(null);
  const [errors, setErrors] = useState<Partial<Record<ReferralField, string>>>({});

  useEffect(() => {
    setSettings(initialSettings);
    setDraft(draftFromSettings(initialSettings));
  }, [initialSettings]);

  function updateField(field: ReferralField, value: string) {
    setDraft((current) => ({ ...current, [field]: value }));
    setSaved(null);
    setErrors((current) => ({ ...current, [field]: undefined }));
  }

  async function saveField(field: ReferralField, explicitValue?: number | null) {
    const parsed = explicitValue === undefined
      ? parseFieldValue(field, draft[field])
      : { value: explicitValue, error: false };
    if (parsed.error) {
      setErrors((current) => ({ ...current, [field]: t.referral_validation_error }));
      return;
    }

    setPending(field);
    setSaved(null);
    setErrors((current) => ({ ...current, [field]: undefined }));
    try {
      const response = await fetch(`/api/cabinet/admin/users/${userId}/referral-settings`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [field]: parsed.value }),
      });
      const body = await response.json().catch(() => null) as { detail?: unknown; error?: unknown } | null;
      if (!response.ok) {
        setErrors((current) => ({
          ...current,
          [field]: resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
            fallback: t.referral_save_error,
            validation: t.referral_validation_error,
            notFound: t.referral_not_found_error,
            conflict: t.referral_save_error,
            unavailable: t.referral_unavailable_error,
          }),
        }));
        return;
      }
      const updated = body as unknown as AdminUserReferralSettings;
      setSettings(updated);
      setDraft(draftFromSettings(updated));
      setSaved(field);
    } catch {
      setErrors((current) => ({ ...current, [field]: t.referral_unavailable_error }));
    } finally {
      setPending(null);
    }
  }

  if (!settings) {
    return (
      <Card>
        <p className="text-sm text-muted-foreground">{t.referral_fetch_error}</p>
      </Card>
    );
  }

  return (
    <Card>
      <div className="flex items-start gap-3 mb-5">
        <UsersRound size={20} className="mt-0.5 text-accent-bright shrink-0" />
        <div>
          <h2 className="text-base font-semibold">{t.referral_settings_heading}</h2>
          <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{t.referral_settings_description}</p>
        </div>
      </div>

      <div className="space-y-4">
        {REFERRAL_FIELDS.map((field) => {
          const override = settings.overrides[field];
          const effective = settings.effective[field];
          return (
            <div key={field} className="rounded-lg border border-border bg-background/40 p-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <label htmlFor={`referral-override-${field}`} className="text-sm font-medium">{fieldLabel(field, t)}</label>
                    <span className={`rounded-md border px-2 py-0.5 text-xs ${override === null ? "border-border text-muted-foreground" : "border-accent-mid/40 text-accent-bright"}`}>
                      {override === null ? t.referral_inherit_global : t.referral_custom_value}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">{fieldHint(field, t)}</p>
                  <div className="mt-3 flex max-w-sm items-center gap-2">
                    <input
                      id={`referral-override-${field}`}
                      type="number"
                      inputMode={field === "cashback_percent" ? "decimal" : "numeric"}
                      min={0}
                      max={field === "cashback_percent" ? 100 : 2147483647}
                      step={field === "cashback_percent" ? 0.01 : 1}
                      value={draft[field]}
                      onChange={(event) => updateField(field, event.target.value)}
                      disabled={pending !== null}
                      placeholder={t.referral_inherit_placeholder}
                      className={inputClass()}
                    />
                    <span className="shrink-0 text-sm text-muted-foreground">{field === "cashback_percent" ? "%" : "₽"}</span>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">{t.referral_blank_clears_hint}</p>
                </div>

                <div className="flex min-w-52 flex-col gap-2 lg:items-end">
                  <div className="text-xs text-muted-foreground">
                    {t.referral_effective_label}: <span className="font-medium text-foreground">{formatEffective(field, effective)}</span>
                  </div>
                  <div className="flex flex-wrap gap-2 lg:justify-end">
                    <Can permission="admin.database.manage">
                      <Button type="button" size="sm" onClick={() => void saveField(field)} disabled={pending !== null}>
                        {pending === field ? t.referral_saving : t.referral_save_button}
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="secondary"
                        onClick={() => void saveField(field, null)}
                        disabled={pending !== null || override === null}
                      >
                        {t.referral_clear_button}
                      </Button>
                    </Can>
                  </div>
                  {saved === field && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.referral_saved_notice}</span>}
                  {errors[field] && <p className="text-xs text-accent-bright lg:text-right">{errors[field]}</p>}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {settings.updated_at && <p className="mt-4 text-xs text-muted-foreground">{t.referral_updated_at_label}: {formatDateTime(settings.updated_at, lang)}</p>}
    </Card>
  );
}
