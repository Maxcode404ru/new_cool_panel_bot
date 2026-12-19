"use client";

import { useMemo, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import type { AdminCampaign, AdminCampaignCreateInput, AdminCampaignUpdateInput, AdminPlan, AdminPrivilege, CampaignBonus, CampaignBonusType } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { formatRub } from "@/lib/format";
import { campaignBotLink } from "@/lib/campaign-links";

interface CampaignFormModalProps {
  mode: "create" | "edit";
  campaign?: AdminCampaign;
  lang: Locale;
  plans: AdminPlan[] | null;
  privileges: AdminPrivilege[] | null;
  t: Translations["admin_campaigns"];
  onClose: () => void;
  onSave: (input: AdminCampaignCreateInput | AdminCampaignUpdateInput) => Promise<string | null>;
}

const BONUS_TYPES: CampaignBonusType[] = ["none", "balance", "plan", "privilege", "discount", "cashback"];
const LABEL_PATTERN = /^[a-z0-9_-]{1,62}$/;
const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME;
const FIELD_CLASS = "h-10 w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";

function initialBonus<T extends CampaignBonus["type"]>(campaign: AdminCampaign | undefined, type: T): Extract<CampaignBonus, { type: T }> | undefined {
  return campaign?.bonuses?.find((bonus): bonus is Extract<CampaignBonus, { type: T }> => bonus.type === type);
}

function numericValue(value: string): number | null {
  const result = Number(value);
  return Number.isFinite(result) ? result : null;
}

export function CampaignFormModal({ mode, campaign, plans, privileges, lang, t, onClose, onSave }: CampaignFormModalProps) {
  const isEditing = mode === "edit";
  const [name, setName] = useState(campaign?.name ?? "");
  const [label, setLabel] = useState(campaign?.label ?? "");
  const [selectedTypes, setSelectedTypes] = useState<CampaignBonusType[]>(
    campaign?.bonuses?.length ? campaign.bonuses.map((bonus) => bonus.type) : ["none"],
  );
  const [balanceAmount, setBalanceAmount] = useState(initialBonus(campaign, "balance")?.amount_rub ?? "100");
  const initialPlan = initialBonus(campaign, "plan");
  const [planId, setPlanId] = useState(String(initialPlan?.plan_id ?? ""));
  const [planDurationMode, setPlanDurationMode] = useState<"days" | "period">(initialPlan?.duration.mode ?? "days");
  const [planDays, setPlanDays] = useState(initialPlan?.duration.mode === "days" ? String(initialPlan.duration.days) : "30");
  const [planPeriodId, setPlanPeriodId] = useState(initialPlan?.duration.mode === "period" ? String(initialPlan.duration.period_id) : "");
  const [privilegeId, setPrivilegeId] = useState(String(initialBonus(campaign, "privilege")?.privilege_id ?? ""));
  const [discountPercent, setDiscountPercent] = useState(String(initialBonus(campaign, "discount")?.percent ?? "10"));
  const initialCashback = initialBonus(campaign, "cashback");
  const [cashbackMode, setCashbackMode] = useState<"percent" | "fixed">(initialCashback?.mode ?? "percent");
  const [cashbackValue, setCashbackValue] = useState(initialCashback?.value ?? "50");
  const [cashbackMinTopup, setCashbackMinTopup] = useState(initialCashback?.min_topup_rub ?? "0");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activePlans = useMemo(() => (plans ?? []).filter((plan) => plan.is_active && !plan.is_archived), [plans]);
  const selectedPlan = activePlans.find((plan) => String(plan.id) === planId) ?? null;
  const planPeriods = selectedPlan?.periods.filter((period): period is typeof period & { id: number } => typeof period.id === "number") ?? [];

  const bonuses = useMemo<CampaignBonus[]>(() => {
    const result: CampaignBonus[] = [];
    for (const type of BONUS_TYPES) {
      if (!selectedTypes.includes(type)) continue;
      if (type === "none") result.push({ type });
      if (type === "balance") result.push({ type, amount_rub: balanceAmount });
      if (type === "plan") {
        result.push({
          type,
          plan_id: Number(planId),
          duration: planDurationMode === "days"
            ? { mode: "days", days: Number(planDays) }
            : { mode: "period", period_id: Number(planPeriodId) },
        });
      }
      if (type === "privilege") result.push({ type, privilege_id: Number(privilegeId) });
      if (type === "discount") result.push({ type, percent: Number(discountPercent) });
      if (type === "cashback") result.push({ type, mode: cashbackMode, value: cashbackValue, min_topup_rub: cashbackMinTopup });
    }
    return result;
  }, [selectedTypes, balanceAmount, planId, planDurationMode, planDays, planPeriodId, privilegeId, discountPercent, cashbackMode, cashbackValue, cashbackMinTopup]);

  const validName = name.trim().length > 0 && name.trim().length <= 100;
  const validLabel = isEditing || LABEL_PATTERN.test(label.trim().toLowerCase());
  const bonusValid = selectedTypes.length > 0 && (
    (selectedTypes.length === 1 && selectedTypes[0] === "none") ||
    (!selectedTypes.includes("none") && selectedTypes.every((type) => type !== "none") &&
      (!selectedTypes.includes("balance") || ((numericValue(balanceAmount) ?? 0) > 0)) &&
      (!selectedTypes.includes("plan") || (
        selectedPlan !== null && (planDurationMode === "days"
          ? Number.isInteger(Number(planDays)) && Number(planDays) > 0 && Number(planDays) <= 3650
          : planPeriods.some((period) => String(period.id) === planPeriodId))
      )) &&
      (!selectedTypes.includes("privilege") || (privileges ?? []).some((privilege) => String(privilege.id) === privilegeId)) &&
      (!selectedTypes.includes("discount") || (Number.isInteger(Number(discountPercent)) && Number(discountPercent) >= 1 && Number(discountPercent) <= 100)) &&
      (!selectedTypes.includes("cashback") || (
        (numericValue(cashbackValue) ?? 0) > 0 &&
        (cashbackMode !== "percent" || Number(cashbackValue) <= 100) &&
        (numericValue(cashbackMinTopup) ?? -1) >= 0
      ))
    )
  );
  const valid = validName && validLabel && bonusValid;
  const initialBonuses = [...(campaign?.bonuses ?? [{ type: "none" as const }])].sort((a, b) => a.type.localeCompare(b.type));
  const initialSnapshot = campaign ? JSON.stringify({ name: campaign.name, bonuses: initialBonuses }) : "";
  const currentSnapshot = JSON.stringify({ name: name.trim(), bonuses: [...bonuses].sort((a, b) => a.type.localeCompare(b.type)) });
  const dirty = !isEditing || currentSnapshot !== initialSnapshot;

  function toggleBonus(type: CampaignBonusType, checked: boolean) {
    setSelectedTypes((current) => {
      if (type === "none") return checked ? ["none"] : [];
      const next = checked
        ? [...current.filter((item) => item !== "none"), type]
        : current.filter((item) => item !== type && item !== "none");
      return next.length > 0 ? next : ["none"];
    });
    setError(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valid || !dirty || pending) return;
    setPending(true);
    setError(null);
    const input: AdminCampaignCreateInput | AdminCampaignUpdateInput = isEditing
      ? { name: name.trim(), bonuses }
      : { name: name.trim(), label: label.trim().toLowerCase(), bonuses };
    const result = await onSave(input);
    setPending(false);
    if (result) {
      setError(result);
      return;
    }
    onClose();
  }

  return (
    <Modal
      onClose={onClose}
      closeLabel={t.cancel_button}
      width="lg"
      dismissible={!pending}
      labelledBy="campaign-form-heading"
      panelClassName="max-h-[calc(100vh-2rem)] overflow-y-auto p-4 sm:p-5"
    >
      <h2 id="campaign-form-heading" className="pr-10 text-base font-semibold">
        {isEditing ? t.edit_modal_heading : t.create_modal_heading}
      </h2>

      <form onSubmit={(event) => void submit(event)} className="mt-5 space-y-5">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="campaign-name" className="mb-1.5 block text-xs text-muted-foreground">{t.field_name_label}</label>
            <input
              id="campaign-name"
              value={name}
              maxLength={100}
              onChange={(event) => { setName(event.target.value); setError(null); }}
              disabled={pending}
              className={FIELD_CLASS}
            />
          </div>
          <div>
            <label htmlFor="campaign-label" className="mb-1.5 block text-xs text-muted-foreground">{t.field_label_label}</label>
            <input
              id="campaign-label"
              value={label}
              maxLength={62}
              onChange={(event) => { setLabel(event.target.value.toLowerCase()); setError(null); }}
              disabled={pending || isEditing}
              placeholder="spring-2026"
              className={FIELD_CLASS}
            />
            <p className="mt-1 text-[11px] text-muted-foreground">
              {isEditing ? t.label_immutable : t.label_help}
              {label && <span className="mt-1 block break-all">/c/{label} · {campaignBotLink(BOT_USERNAME, label) ?? `?start=${label}`}</span>}
            </p>
          </div>
        </div>

        <div>
          <h3 className="mb-2 text-sm font-semibold">{t.bonus_heading}</h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {BONUS_TYPES.map((type) => (
              <label key={type} className="flex cursor-pointer items-center gap-2 rounded-lg border border-border bg-background/40 px-3 py-2 text-sm has-[:checked]:border-accent-mid has-[:checked]:bg-accent/10">
                <input
                  type="checkbox"
                  checked={selectedTypes.includes(type)}
                  onChange={(event) => toggleBonus(type, event.target.checked)}
                  disabled={pending}
                  className="accent-accent-bright"
                />
                <span>{t[`bonus_${type}` as keyof typeof t] as string}</span>
              </label>
            ))}
          </div>
        </div>

        {selectedTypes.includes("balance") && (
          <div className="rounded-lg border border-border bg-background/30 p-3">
            <label htmlFor="campaign-balance-amount" className="mb-1.5 block text-xs text-muted-foreground">{t.balance_amount_label}</label>
            <input id="campaign-balance-amount" type="number" min="0.01" step="0.01" value={balanceAmount} onChange={(event) => setBalanceAmount(event.target.value)} disabled={pending} className={FIELD_CLASS} />
          </div>
        )}

        {selectedTypes.includes("plan") && (
          <div className="rounded-lg border border-border bg-background/30 p-3">
            <h3 className="mb-3 text-sm font-semibold">{t.plan_bonus_heading}</h3>
            {plans === null ? (
              <p className="text-xs text-muted-foreground">{t.plans_unavailable}</p>
            ) : (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="campaign-plan" className="mb-1.5 block text-xs text-muted-foreground">{t.plan_label}</label>
                  <select id="campaign-plan" value={planId} onChange={(event) => { setPlanId(event.target.value); setPlanPeriodId(""); }} disabled={pending} className={FIELD_CLASS}>
                    <option value="">{t.select_plan_placeholder}</option>
                    {activePlans.map((plan) => <option key={plan.id} value={plan.id}>{lang === "ru" ? plan.name_ru : plan.name_en}</option>)}
                  </select>
                </div>
                <div>
                  <label htmlFor="campaign-plan-duration-mode" className="mb-1.5 block text-xs text-muted-foreground">{t.plan_duration_label}</label>
                  <select id="campaign-plan-duration-mode" value={planDurationMode} onChange={(event) => setPlanDurationMode(event.target.value as "days" | "period")} disabled={pending} className={FIELD_CLASS}>
                    <option value="days">{t.plan_duration_days}</option>
                    <option value="period">{t.plan_duration_period}</option>
                  </select>
                </div>
                {planDurationMode === "days" ? (
                  <div>
                    <label htmlFor="campaign-plan-days" className="mb-1.5 block text-xs text-muted-foreground">{t.plan_days_label}</label>
                    <input id="campaign-plan-days" type="number" min="1" max="3650" step="1" value={planDays} onChange={(event) => setPlanDays(event.target.value)} disabled={pending} className={FIELD_CLASS} />
                  </div>
                ) : (
                  <div>
                    <label htmlFor="campaign-plan-period" className="mb-1.5 block text-xs text-muted-foreground">{t.plan_period_label}</label>
                    <select id="campaign-plan-period" value={planPeriodId} onChange={(event) => setPlanPeriodId(event.target.value)} disabled={pending || planPeriods.length === 0} className={FIELD_CLASS}>
                      <option value="">{t.select_period_placeholder}</option>
                      {planPeriods.map((period) => <option key={period.id} value={period.id}>{t.period_days.replace("{days}", String(period.duration_days))} · {formatRub(period.price)}</option>)}
                    </select>
                    {planPeriods.length === 0 && <p className="mt-1 text-[11px] text-muted-foreground">{t.plan_periods_empty}</p>}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {selectedTypes.includes("privilege") && (
          <div className="rounded-lg border border-border bg-background/30 p-3">
            <label htmlFor="campaign-privilege" className="mb-1.5 block text-xs text-muted-foreground">{t.privilege_label}</label>
            {privileges === null ? (
              <p className="text-xs text-muted-foreground">{t.privileges_unavailable}</p>
            ) : (
              <select id="campaign-privilege" value={privilegeId} onChange={(event) => setPrivilegeId(event.target.value)} disabled={pending} className={FIELD_CLASS}>
                <option value="">{t.select_privilege_placeholder}</option>
                {privileges.map((privilege) => <option key={privilege.id} value={privilege.id}>{privilege.name}</option>)}
              </select>
            )}
          </div>
        )}

        {selectedTypes.includes("discount") && (
          <div className="rounded-lg border border-border bg-background/30 p-3">
            <label htmlFor="campaign-discount" className="mb-1.5 block text-xs text-muted-foreground">{t.discount_percent_label}</label>
            <div className="flex items-center gap-2">
              <input id="campaign-discount" type="number" min="1" max="100" step="1" value={discountPercent} onChange={(event) => setDiscountPercent(event.target.value)} disabled={pending} className={FIELD_CLASS} />
              <span className="text-sm text-muted-foreground">%</span>
            </div>
            <p className="mt-1 text-[11px] text-muted-foreground">{t.discount_max_hint}</p>
          </div>
        )}

        {selectedTypes.includes("cashback") && (
          <div className="rounded-lg border border-border bg-background/30 p-3">
            <h3 className="mb-3 text-sm font-semibold">{t.cashback_heading}</h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="campaign-cashback-mode" className="mb-1.5 block text-xs text-muted-foreground">{t.cashback_mode_label}</label>
                <select id="campaign-cashback-mode" value={cashbackMode} onChange={(event) => setCashbackMode(event.target.value as "percent" | "fixed")} disabled={pending} className={FIELD_CLASS}>
                  <option value="percent">{t.cashback_percent}</option>
                  <option value="fixed">{t.cashback_fixed}</option>
                </select>
              </div>
              <div>
                <label htmlFor="campaign-cashback-value" className="mb-1.5 block text-xs text-muted-foreground">{t.cashback_value_label}</label>
                <input id="campaign-cashback-value" type="number" min="0.01" max={cashbackMode === "percent" ? "100" : undefined} step="0.01" value={cashbackValue} onChange={(event) => setCashbackValue(event.target.value)} disabled={pending} className={FIELD_CLASS} />
              </div>
              <div>
                <label htmlFor="campaign-cashback-min" className="mb-1.5 block text-xs text-muted-foreground">{t.cashback_min_topup_label}</label>
                <input id="campaign-cashback-min" type="number" min="0" step="0.01" value={cashbackMinTopup} onChange={(event) => setCashbackMinTopup(event.target.value)} disabled={pending} className={FIELD_CLASS} />
              </div>
            </div>
            <p className="mt-2 text-[11px] text-muted-foreground">{t.cashback_first_topup_hint}</p>
          </div>
        )}

        {error && <p className="text-sm text-accent-bright" role="alert">{error}</p>}
        {!valid && <p className="text-xs text-muted-foreground">{t.validation_hint}</p>}

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="secondary" onClick={onClose} disabled={pending}>{t.cancel_button}</Button>
          <Button type="submit" disabled={!valid || !dirty || pending}>
            {pending ? t.saving : isEditing ? t.save_button : t.create_submit_button}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
