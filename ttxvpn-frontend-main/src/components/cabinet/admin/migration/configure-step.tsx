"use client";

import { useState } from "react";
import { Switch } from "@/components/ui/switch";
import { ConflictsPanel } from "@/components/cabinet/admin/migration/conflicts-panel";
import { ExistingUsersPanel } from "@/components/cabinet/admin/migration/existing-users-panel";
import type { Translations } from "@/lib/i18n";
import type {
  AdminPlan,
  MigrationConfig,
  MigrationExistingUserAction,
  MigrationSessionOut,
  MigrationTariffMappingEntry,
  MigrationUserScope,
  MigrationValidateResponse,
} from "@/lib/api";
import {
  MIGRATION_PROVIDER_CATEGORIES,
  type MigrationProviderCategory,
} from "@/lib/migration-constants";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface ConfigureStepProps {
  session: MigrationSessionOut;
  plans: AdminPlan[];
  t: Translations["admin_migration"];
  onSessionUpdate: (session: MigrationSessionOut) => void;
}

const PROVIDER_LABEL_KEYS: Record<MigrationProviderCategory, keyof Translations["admin_migration"]> = {
  telegram: "provider_telegram",
  google: "provider_google",
  yandex: "provider_yandex",
  discord: "provider_discord",
  other_unknown: "provider_other_unknown",
};

const SCOPE_OPTIONS: { value: MigrationUserScope; labelKey: keyof Translations["admin_migration"] }[] = [
  { value: "ALL", labelKey: "scope_all" },
  { value: "ACTIVE_ONLY", labelKey: "scope_active_only" },
  { value: "EVER_SUBSCRIBED", labelKey: "scope_ever_subscribed" },
];

const EXISTING_ACTION_OPTIONS: { value: MigrationExistingUserAction; labelKey: keyof Translations["admin_migration"] }[] = [
  { value: "sync", labelKey: "existing_action_sync" },
  { value: "create", labelKey: "existing_action_create" },
  { value: "skip", labelKey: "existing_action_skip" },
];

function defaultProviderFilter(config: MigrationConfig): Record<MigrationProviderCategory, boolean> {
  const stored = config.provider_filter ?? {};
  const result = {} as Record<MigrationProviderCategory, boolean>;
  for (const category of MIGRATION_PROVIDER_CATEGORIES) result[category] = stored[category] ?? true;
  return result;
}

export function ConfigureStep({ session, plans, t, onSessionUpdate }: ConfigureStepProps) {
  const [tariffMapping, setTariffMapping] = useState<Record<string, MigrationTariffMappingEntry>>(
    session.config.tariff_mapping ?? {}
  );
  const [providerFilter, setProviderFilter] = useState(defaultProviderFilter(session.config));
  const [userScope, setUserScope] = useState<MigrationUserScope>(session.config.user_scope ?? "ALL");
  const [existingDefaultAction, setExistingDefaultAction] = useState<MigrationExistingUserAction>(
    session.config.existing_user_default_action ?? "sync"
  );
  const [saving, setSaving] = useState(false);
  const [validation, setValidation] = useState<MigrationValidateResponse | null>(null);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string[] | string | null>(null);

  async function patchConfig(partial: MigrationConfig) {
    setSaving(true);
    setValidation(null);
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/config`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(partial),
      });
      if (res.ok) {
        onSessionUpdate(await res.json());
      }
    } finally {
      setSaving(false);
    }
  }

  function handleTariffChange(bucket: string, planId: number | null, periodId: number | null) {
    const next = { ...tariffMapping };
    if (planId === null) {
      delete next[bucket];
    } else {
      next[bucket] = { plan_id: planId, period_id: periodId ?? undefined };
    }
    setTariffMapping(next);
    patchConfig({ tariff_mapping: next });
  }

  function handleProviderToggle(category: MigrationProviderCategory, value: boolean) {
    const next = { ...providerFilter, [category]: value };
    setProviderFilter(next);
    patchConfig({ provider_filter: next });
  }

  function handleScopeChange(value: MigrationUserScope) {
    setUserScope(value);
    patchConfig({ user_scope: value });
  }

  function handleExistingDefaultChange(value: MigrationExistingUserAction) {
    setExistingDefaultAction(value);
    patchConfig({ existing_user_default_action: value });
  }

  function handleConflictItemResolved(updated: MigrationSessionOut) {
    setValidation(null);
    onSessionUpdate(updated);
  }

  async function handleValidate() {
    setSaving(true);
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/validate`, { method: "POST" });
      if (res.ok) setValidation(await res.json());
    } finally {
      setSaving(false);
    }
  }

  async function handleStart() {
    setStarting(true);
    setStartError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${session.id}/start`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        setStartError(data.error === "validation_failed" ? data.reasons : t.start_error_generic);
        setStarting(false);
        return;
      }
      onSessionUpdate(data);
    } catch {
      setStartError(t.start_error_generic);
      setStarting(false);
    }
  }

  const tariffBuckets = session.analysis_snapshot.tariffs;
  const hasNullBucket = session.analysis_snapshot.null_tariff_count > 0;
  const preview = session.selection_preview;

  return (
    <div className="space-y-6">
      <Card padding="md">
        <h2 className="text-base font-semibold mb-1">{t.preview_heading}</h2>
        <p className="text-xs text-muted-foreground mb-4">{t.preview_description}</p>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
          <PreviewStat label={t.preview_selected} value={preview.selected} />
          <PreviewStat label={t.preview_active} value={preview.active} />
          <PreviewStat label={t.preview_expired} value={preview.expired} />
          <PreviewStat label={t.preview_never_subscribed} value={preview.never_subscribed} />
          <PreviewStat label={t.preview_existing} value={preview.existing_users} />
          <PreviewStat label={t.preview_new} value={preview.new_users} />
        </div>
      </Card>

      <Card padding="md">
        <h2 className="text-base font-semibold mb-3">{t.scope_heading}</h2>
        <div className="flex flex-wrap gap-2">
          {SCOPE_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => handleScopeChange(option.value)}
              disabled={saving}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                userScope === option.value
                  ? "bg-accent/20 border-accent/40 text-accent-bright"
                  : "border-border text-muted-foreground hover:text-foreground hover:bg-muted"
              }`}
            >
              {t[option.labelKey]}
            </button>
          ))}
        </div>
      </Card>

      <Card padding="md">
        <h2 className="text-base font-semibold mb-3">{t.provider_filter_heading}</h2>
        <div className="space-y-2">
          {MIGRATION_PROVIDER_CATEGORIES.map((category) => (
            <div key={category} className="flex items-center justify-between gap-3">
              <span className="text-sm">
                {t[PROVIDER_LABEL_KEYS[category]]}
                <span className="ml-2 text-xs text-muted-foreground">
                  {preview.provider_counts[category] ?? 0}
                </span>
              </span>
              <Switch
                checked={providerFilter[category]}
                onCheckedChange={(v) => handleProviderToggle(category, v)}
                disabled={saving}
                ariaLabel={t[PROVIDER_LABEL_KEYS[category]]}
              />
            </div>
          ))}
        </div>
      </Card>

      <Card padding="md">
        <h2 className="text-base font-semibold mb-1">{t.tariff_mapping_heading}</h2>
        <p className="text-xs text-muted-foreground mb-4">{t.tariff_mapping_description}</p>
        <div className="space-y-2">
          {tariffBuckets.map((tariff) => (
            <TariffMappingRow
              key={tariff.id}
              bucketKey={String(tariff.id)}
              label={tariff.name}
              plans={plans}
              mapping={tariffMapping[String(tariff.id)]}
              onChange={handleTariffChange}
              t={t}
            />
          ))}
          {hasNullBucket && (
            <TariffMappingRow
              bucketKey="null"
              label={t.tariff_null_bucket_label}
              plans={plans}
              mapping={tariffMapping.null}
              onChange={handleTariffChange}
              t={t}
            />
          )}
        </div>
      </Card>

      <Card padding="md">
        <h2 className="text-base font-semibold mb-3">{t.existing_user_default_heading}</h2>
        <div className="flex flex-wrap gap-2">
          {EXISTING_ACTION_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              onClick={() => handleExistingDefaultChange(option.value)}
              disabled={saving}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                existingDefaultAction === option.value
                  ? "bg-accent/20 border-accent/40 text-accent-bright"
                  : "border-border text-muted-foreground hover:text-foreground hover:bg-muted"
              }`}
            >
              {t[option.labelKey]}
            </button>
          ))}
        </div>
      </Card>

      {preview.existing_users > 0 && (
        <ExistingUsersPanel
          sessionId={session.id}
          defaultAction={existingDefaultAction}
          overrides={session.config.existing_user_overrides ?? {}}
          onSessionUpdate={onSessionUpdate}
          t={t}
        />
      )}

      {session.conflicts > 0 && (
        <ConflictsPanel
          sessionId={session.id}
          conflictCount={session.conflicts}
          onSessionUpdate={handleConflictItemResolved}
          t={t}
        />
      )}

      <Card padding="md">
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={handleValidate}
            disabled={saving}
            className={buttonVariants({ variant: "secondary" })}
          >
            {t.validate_button}
          </button>
          <button
            type="button"
            onClick={handleStart}
            disabled={starting || !validation?.ready}
            className={buttonVariants({ variant: "primary", className: "disabled:opacity-40" })}
          >
            {starting ? t.starting : t.start_button}
          </button>
        </div>

        {validation && !validation.ready && (
          <div className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-500 space-y-1">
            {validation.blocking_reasons.map((reason) => (
              <p key={reason}>{reason}</p>
            ))}
          </div>
        )}
        {validation?.ready && (
          <p className="mt-3 text-xs text-green-500">{t.validate_ready}</p>
        )}
        {startError && (
          <div className="mt-4 rounded-lg border border-accent/30 bg-accent/10 p-3 text-xs text-accent-bright space-y-1">
            {Array.isArray(startError) ? startError.map((reason) => <p key={reason}>{reason}</p>) : <p>{startError}</p>}
          </div>
        )}
      </Card>
    </div>
  );
}

function PreviewStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="bg-background/40 border border-border rounded-lg px-3 py-2">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-2xl font-bold">{value}</div>
    </div>
  );
}

function TariffMappingRow({
  bucketKey,
  label,
  plans,
  mapping,
  onChange,
  t,
}: {
  bucketKey: string;
  label: string;
  plans: AdminPlan[];
  mapping: MigrationTariffMappingEntry | undefined;
  onChange: (bucket: string, planId: number | null, periodId: number | null) => void;
  t: Translations["admin_migration"];
}) {
  const selectedPlan = plans.find((p) => p.id === mapping?.plan_id);

  return (
    <div className="flex flex-wrap items-center gap-2 py-2 border-b border-border/50 last:border-0">
      <span className="text-sm min-w-[160px] flex-1">{label}</span>
      <select
        value={mapping?.plan_id ?? ""}
        onChange={(e) => {
          const planId = e.target.value ? Number(e.target.value) : null;
          onChange(bucketKey, planId, null);
        }}
        className="bg-background/60 border border-border rounded-md px-2 py-1.5 text-xs focus:outline-hidden focus:border-accent-mid"
      >
        <option value="">{t.tariff_unmapped_option}</option>
        {plans.map((plan) => (
          <option key={plan.id} value={plan.id}>
            {plan.name_ru}
          </option>
        ))}
      </select>
      {selectedPlan && selectedPlan.periods.length > 0 && (
        <select
          value={mapping?.period_id ?? ""}
          onChange={(e) => onChange(bucketKey, mapping?.plan_id ?? null, e.target.value ? Number(e.target.value) : null)}
          className="bg-background/60 border border-border rounded-md px-2 py-1.5 text-xs focus:outline-hidden focus:border-accent-mid"
        >
          <option value="">{t.tariff_no_period_option}</option>
          {selectedPlan.periods.map((period) => (
            <option key={period.id} value={period.id}>
              {period.duration_days} {t.tariff_period_days_suffix}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
