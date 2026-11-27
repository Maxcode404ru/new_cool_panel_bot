"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import type { Translations } from "@/lib/i18n";
import type { AdminPlan, AdminPlanInput, AdminPlanType, AdminSquad, AdminPrivilege, TrafficResetMode } from "@/lib/api";
import { BilingualField } from "@/components/cabinet/admin/plans/bilingual-field";
import { SquadsSelect } from "@/components/cabinet/admin/plans/squads-select";
import { PrivilegesSelect } from "@/components/cabinet/admin/plans/privileges-select";
import { PeriodsEditor } from "@/components/cabinet/admin/plans/periods-editor";
import { buttonVariants } from "@/components/ui/button-variants";
import { Switch } from "@/components/ui/switch";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { planIconInput } from "@/lib/plan-icon-input";
import { adminPlanSaveErrorMessage } from "@/lib/admin-plan-errors";
import { planLocationCategoriesInput } from "@/lib/plan-location-input";
import { LocationCategoriesEditor } from "@/components/cabinet/admin/plans/location-categories-editor";

const GB = 1024 ** 3;

interface PlanFormProps {
  mode: "create" | "edit";
  planType: AdminPlanType;
  initialPlan?: AdminPlan;
  planId?: number;
  squads: AdminSquad[] | null;
  privileges: AdminPrivilege[] | null;
  t: Translations["admin_plans"];
}

function emptyPlan(planType: AdminPlanType): AdminPlanInput {
  return {
    plan_type: planType,
    name_ru: "",
    name_en: "",
    icon_source_url: null,
    is_active: true,
    sort_order: 100,
    traffic_limit_bytes: 100 * GB,
    device_limit_default: 3,
    device_limit_max: planType === "periodic" ? 3 : null,
    device_addon_price_per_30_days: planType === "periodic" ? "0.00" : null,
    traffic_addon_enabled: false,
    traffic_addon_price_per_gb: null,
    traffic_reset_mode: planType === "periodic" ? "global_monthly" : null,
    daily_price: planType === "daily" ? "0.00" : null,
    trial_days: planType === "trial" ? 3 : null,
    trial_carry_over_enabled: planType === "trial" ? false : null,
    squad_ids: [],
    periods: planType === "periodic" ? [{ duration_days: 30, price: "0.00" }] : [],
    is_archived: false,
    privilege_ids: [],
    location_categories: [],
  };
}

function textInputClass() {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
}

export function PlanForm({ mode, planType, initialPlan, planId, squads, privileges, t }: PlanFormProps) {
  const router = useRouter();
  const [plan, setPlan] = useState<AdminPlanInput>(() =>
    initialPlan
      ? {
          plan_type: initialPlan.plan_type,
          name_ru: initialPlan.name_ru,
          name_en: initialPlan.name_en,
          icon_source_url: initialPlan.icon_source_url ?? null,
          is_active: initialPlan.is_active,
          sort_order: initialPlan.sort_order,
          traffic_limit_bytes: initialPlan.traffic_limit_bytes,
          device_limit_default: initialPlan.device_limit_default,
          device_limit_max: initialPlan.device_limit_max,
          device_addon_price_per_30_days: initialPlan.device_addon_price_per_30_days,
          traffic_addon_enabled: initialPlan.traffic_addon_enabled,
          traffic_addon_price_per_gb: initialPlan.traffic_addon_price_per_gb,
          traffic_reset_mode: initialPlan.traffic_reset_mode,
          daily_price: initialPlan.daily_price,
          trial_days: initialPlan.trial_days,
          trial_carry_over_enabled: initialPlan.trial_carry_over_enabled,
          squad_ids: initialPlan.squad_ids,
          periods: initialPlan.periods,
          is_archived: initialPlan.is_archived,
          privilege_ids: initialPlan.privilege_ids,
          location_categories: initialPlan.location_categories?.map((category) => ({
            name: category.name,
            locations: category.locations.map((location) => ({ ...location })),
          })) ?? [],
        }
      : emptyPlan(planType)
  );
  const [persistedPlan, setPersistedPlan] = useState<AdminPlan | null>(initialPlan ?? null);
  const [unlimited, setUnlimited] = useState(plan.traffic_limit_bytes === null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function set<K extends keyof AdminPlanInput>(key: K, value: AdminPlanInput[K]) {
    setPlan((prev) => ({ ...prev, [key]: value }));
  }

  const trafficGb = plan.traffic_limit_bytes !== null ? Math.round(plan.traffic_limit_bytes / GB) : 0;
  const purchasableDevices =
    plan.device_limit_max !== null ? Math.max(0, plan.device_limit_max - plan.device_limit_default) : null;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      const creating = mode === "create" && persistedPlan === null;
      const currentPlanId = persistedPlan?.id ?? planId;
      const url = creating ? "/api/cabinet/admin/plans" : `/api/cabinet/admin/plans/${currentPlanId}`;
      const method = creating ? "POST" : "PATCH";
      const { icon_source_url, location_categories, ...fields } = plan;
      const payload = {
        ...fields,
        location_categories: planLocationCategoriesInput(location_categories, persistedPlan?.location_categories ?? []),
        ...planIconInput(icon_source_url ?? null, persistedPlan?.icon_source_url ?? null),
      };
      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const body: { error?: unknown } | null = await res.json().catch(() => null);
        setError(adminPlanSaveErrorMessage(body?.error, t));
        return;
      }
      const saved: AdminPlan = await res.json();
      setPersistedPlan(saved);
      if (saved.icon_source_url !== (plan.icon_source_url ?? null)) {
        setError(t.icon_save_error);
        return;
      }
      if (!Array.isArray(saved.location_categories)) {
        setError(t.location_settings_backend_pending);
        return;
      }
      router.push("/admin/commerce/plans");
    } catch {
      setError(t.save_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6 max-w-2xl">
      <BilingualField
        label={t.field_name}
        valueRu={plan.name_ru}
        valueEn={plan.name_en}
        onChangeRu={(v) => set("name_ru", v)}
        onChangeEn={(v) => set("name_en", v)}
        t={t}
      />
      <div>
        <label htmlFor="plan-icon-url" className="text-sm text-muted-foreground block mb-1.5">{t.field_icon_url}</label>
        <input
          id="plan-icon-url"
          type="url"
          inputMode="url"
          pattern="https://.*"
          maxLength={2048}
          value={plan.icon_source_url ?? ""}
          onChange={(e) => set("icon_source_url", e.target.value.trim() || null)}
          placeholder="https://example.com/icon.webp"
          className={textInputClass()}
        />
        <p className="text-xs text-muted-foreground mt-1">
          {t.icon_url_hint}
        </p>
        {initialPlan && (
          <div className="mt-3 text-sm">
            <PlanName name={initialPlan.name_ru} planId={initialPlan.id} iconRevision={initialPlan.icon_revision} />
          </div>
        )}
      </div>

      <LocationCategoriesEditor
        planId={persistedPlan?.id ?? planId}
        categories={plan.location_categories}
        onChange={(categories) => set("location_categories", categories)}
        t={t}
      />

      {planType === "daily" && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_daily_price}</label>
          <input
            type="text"
            value={plan.daily_price ?? ""}
            onChange={(e) => set("daily_price", e.target.value)}
            className={`w-32 ${textInputClass()}`}
          />
        </div>
      )}

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_traffic_limit}</label>
        <div className="flex flex-wrap items-center gap-3">
          <input
            type="number"
            min={0}
            disabled={unlimited}
            value={trafficGb}
            onChange={(e) => set("traffic_limit_bytes", Number(e.target.value) * GB)}
            className={`w-32 disabled:opacity-40 ${textInputClass()}`}
          />
          <div className="flex items-center gap-3 text-sm text-muted-foreground">
            <span>{t.field_traffic_unlimited}</span>
            <Switch
              checked={unlimited}
              onCheckedChange={(checked) => {
                setUnlimited(checked);
                set("traffic_limit_bytes", checked ? null : (trafficGb || 100) * GB);
              }}
              ariaLabel={t.field_traffic_unlimited}
            />
          </div>
        </div>
      </div>

      {planType === "periodic" && (
        <>
          <div className="flex items-center justify-between gap-4 text-sm text-muted-foreground">
            <span>{t.field_traffic_addon_enabled}</span>
            <Switch
              checked={plan.traffic_addon_enabled}
              onCheckedChange={(checked) => set("traffic_addon_enabled", checked)}
              ariaLabel={t.field_traffic_addon_enabled}
            />
          </div>
          {plan.traffic_addon_enabled && (
            <div>
              <label className="text-sm text-muted-foreground block mb-1.5">{t.field_traffic_addon_price}</label>
              <input
                type="text"
                value={plan.traffic_addon_price_per_gb ?? ""}
                onChange={(e) => set("traffic_addon_price_per_gb", e.target.value)}
                className={`w-32 ${textInputClass()}`}
              />
            </div>
          )}
        </>
      )}

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_device_default}</label>
        <input
          type="number"
          min={0}
          value={plan.device_limit_default}
          onChange={(e) => set("device_limit_default", Number(e.target.value))}
          className={`w-32 ${textInputClass()}`}
        />
      </div>

      {planType === "periodic" && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_device_addon_price}</label>
            <input
              type="text"
              value={plan.device_addon_price_per_30_days ?? ""}
              onChange={(e) => set("device_addon_price_per_30_days", e.target.value)}
              className={textInputClass()}
            />
          </div>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_device_limit_max}</label>
            <input
              type="number"
              min={plan.device_limit_default}
              value={plan.device_limit_max ?? ""}
              onChange={(e) => set("device_limit_max", e.target.value ? Number(e.target.value) : null)}
              className={textInputClass()}
            />
            {purchasableDevices !== null && (
              <p className="text-xs text-muted-foreground mt-1">
                {t.device_limit_max_hint}: +{purchasableDevices}
              </p>
            )}
          </div>
        </div>
      )}

      {planType !== "trial" && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_sort_order}</label>
          <input
            type="number"
            value={plan.sort_order}
            onChange={(e) => set("sort_order", Number(e.target.value))}
            className={`w-32 ${textInputClass()}`}
          />
        </div>
      )}

      {planType === "trial" && (
        <>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_trial_days}</label>
            <input
              type="number"
              min={1}
              value={plan.trial_days ?? 1}
              onChange={(e) => set("trial_days", Number(e.target.value))}
              className={`w-32 ${textInputClass()}`}
            />
          </div>
          <div>
            <div className="flex items-center justify-between gap-4 text-sm text-muted-foreground">
              <span>{t.field_trial_carry_over}</span>
              <Switch
                checked={plan.trial_carry_over_enabled ?? false}
                onCheckedChange={(checked) => set("trial_carry_over_enabled", checked)}
                ariaLabel={t.field_trial_carry_over}
              />
            </div>
            <p className="text-xs text-muted-foreground mt-1">{t.trial_carry_over_hint}</p>
          </div>
        </>
      )}

      {planType === "periodic" && (
        <PeriodsEditor periods={plan.periods} onChange={(periods) => set("periods", periods)} t={t} />
      )}

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_squads}</label>
        <SquadsSelect squads={squads} selected={plan.squad_ids} onChange={(ids) => set("squad_ids", ids)} t={t} />
      </div>

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_privilege_ids}</label>
        <PrivilegesSelect privileges={privileges} selected={plan.privilege_ids} onChange={(ids) => set("privilege_ids", ids)} t={t} />
        <p className="text-xs text-muted-foreground mt-1">{t.field_privilege_ids_hint}</p>
      </div>

      <div>
        <div className="flex items-center justify-between gap-4 text-sm text-muted-foreground">
          <span>{t.field_is_archived}</span>
          <Switch checked={plan.is_archived} onCheckedChange={(checked) => set("is_archived", checked)} ariaLabel={t.field_is_archived} />
        </div>
        <p className="text-xs text-muted-foreground mt-1">{t.field_is_archived_hint}</p>
      </div>

      {planType === "periodic" && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_traffic_reset_mode}</label>
          <div className="flex flex-col gap-2">
            {(["global_monthly", "billing_cycle_monthly"] as TrafficResetMode[]).map((resetMode) => (
              <label key={resetMode} className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="traffic_reset_mode"
                  checked={plan.traffic_reset_mode === resetMode}
                  onChange={() => set("traffic_reset_mode", resetMode)}
                />
                {resetMode === "global_monthly" ? t.reset_mode_global : t.reset_mode_billing_cycle}
              </label>
            ))}
          </div>
        </div>
      )}

      {error && <p className="text-sm text-accent-bright">{error}</p>}

      <div className="flex items-center gap-3 pt-2">
        <button
          type="submit"
          disabled={pending}
          className={buttonVariants({ variant: "primary" })}
        >
          {pending ? t.saving : mode === "create" && persistedPlan === null ? t.create_submit_button : t.save_button}
        </button>
        <button
          type="button"
          onClick={() => router.push("/admin/commerce/plans")}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t.cancel_button}
        </button>
      </div>
    </form>
  );
}
