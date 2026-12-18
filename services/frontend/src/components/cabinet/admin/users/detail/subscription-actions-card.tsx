"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import type { Translations } from "@/lib/i18n";
import type { AdminPlan } from "@/lib/api";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface SubscriptionActionsCardProps {
  userId: number;
  hasPlan: boolean;
  plans: AdminPlan[];
  t: Translations["admin_users"];
}

type ActionKey = "change_plan" | "add_days" | "deduct_days" | "create" | null;

const periodicPlans = (plans: AdminPlan[]) => plans.filter((p) => p.plan_type === "periodic" && p.periods.length > 0);

export function SubscriptionActionsCard({ userId, hasPlan, plans, t }: SubscriptionActionsCardProps) {
  const router = useRouter();
  const [open, setOpen] = useState<ActionKey>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [planId, setPlanId] = useState<number | null>(periodicPlans(plans)[0]?.id ?? null);
  const [periodId, setPeriodId] = useState<number | null>(null);
  const [days, setDays] = useState("");

  const selectedPlan = plans.find((p) => p.id === planId) ?? null;

  function toggle(key: ActionKey) {
    setError(null);
    setOpen((prev) => (prev === key ? null : key));
  }

  async function run(url: string, body: Record<string, unknown> | undefined, method: "POST" = "POST") {
    setPending(true);
    setError(null);
    try {
      const res = await fetch(url, {
        method,
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!res.ok) throw new Error("action failed");
      setOpen(null);
      setDays("");
      router.refresh();
    } catch {
      setError(t.detail_action_error);
    } finally {
      setPending(false);
    }
  }

  function submitChangePlan() {
    if (planId === null) return;
    run(`/api/cabinet/admin/users/${userId}/subscription/change-plan`, { plan_id: planId });
  }

  function submitAddDays() {
    const value = Number(days);
    if (!Number.isFinite(value) || value <= 0) return;
    run(`/api/cabinet/admin/users/${userId}/subscription/add-days`, { days: value });
  }

  function submitDeductDays() {
    const value = Number(days);
    if (!Number.isFinite(value) || value <= 0) return;
    run(`/api/cabinet/admin/users/${userId}/subscription/deduct-days`, { days: value });
  }

  function submitRemovePlan() {
    if (!window.confirm(t.detail_remove_confirm)) return;
    run(`/api/cabinet/admin/users/${userId}/subscription/disable`, undefined);
  }

  function submitActivate() {
    if (!window.confirm(t.detail_activate_confirm)) return;
    run(`/api/cabinet/admin/users/${userId}/subscription/activate`, undefined);
  }

  function submitCreate() {
    if (planId === null || periodId === null) return;
    run(`/api/cabinet/admin/users/${userId}/subscription/create`, { plan_id: planId, period_id: periodId });
  }

  const btnClass = buttonVariants({ variant: "secondary", size: "sm" });
  const primaryBtnClass = buttonVariants({ variant: "primary", size: "sm" });

  return (
    <Can permission="admin.database.manage">
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.detail_actions_heading}</h2>

      <div className="flex flex-wrap gap-3 mb-3">
        {hasPlan ? (
          <button type="button" onClick={() => toggle("change_plan")} disabled={pending} className={btnClass}>
            {t.detail_change_plan_button}
          </button>
        ) : (
          <button type="button" onClick={() => toggle("create")} disabled={pending} className={btnClass}>
            {t.detail_create_sub_button}
          </button>
        )}
        <button type="button" onClick={() => toggle("add_days")} disabled={pending} className={btnClass}>
          {t.detail_add_days_button}
        </button>
        <button type="button" onClick={() => toggle("deduct_days")} disabled={pending} className={btnClass}>
          {t.detail_deduct_days_button}
        </button>
        {hasPlan && (
          <button type="button" onClick={submitRemovePlan} disabled={pending} className={btnClass}>
            {t.detail_remove_sub_button}
          </button>
        )}
        <button type="button" onClick={submitActivate} disabled={pending} className={btnClass}>
          {t.detail_activate_account_button}
        </button>
      </div>

      <MenuPresence>
        {open === "change_plan" && (
          <MenuReveal className="bg-background/40 border border-border rounded-lg p-4 space-y-3">
          <label className="text-xs text-muted-foreground block">{t.detail_choose_plan_label}</label>
          <select
            value={planId ?? ""}
            onChange={(e) => setPlanId(Number(e.target.value))}
            className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
          >
            {plans.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name_ru}
              </option>
            ))}
          </select>
          <button type="button" onClick={submitChangePlan} disabled={pending || planId === null} className={primaryBtnClass}>
            {t.detail_confirm_button}
          </button>
          </MenuReveal>
        )}
      </MenuPresence>

      <MenuPresence>
        {(open === "add_days" || open === "deduct_days") && (
          <MenuReveal className="bg-background/40 border border-border rounded-lg p-4 space-y-3">
          <label className="text-xs text-muted-foreground block">{t.detail_days_label}</label>
          <input
            type="number"
            min={1}
            value={days}
            onChange={(e) => setDays(e.target.value)}
            className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
          />
          <button
            type="button"
            onClick={open === "add_days" ? submitAddDays : submitDeductDays}
            disabled={pending}
            className={primaryBtnClass}
          >
            {t.detail_confirm_button}
          </button>
          </MenuReveal>
        )}
      </MenuPresence>

      <MenuPresence>
        {open === "create" && (
          <MenuReveal className="bg-background/40 border border-border rounded-lg p-4 space-y-3">
          <label className="text-xs text-muted-foreground block">{t.detail_choose_plan_label}</label>
          <select
            value={planId ?? ""}
            onChange={(e) => {
              setPlanId(Number(e.target.value));
              setPeriodId(null);
            }}
            className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
          >
            {periodicPlans(plans).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name_ru}
              </option>
            ))}
          </select>
          {selectedPlan && selectedPlan.periods.length > 0 && (
            <>
              <label className="text-xs text-muted-foreground block">{t.detail_choose_period_label}</label>
              <select
                value={periodId ?? ""}
                onChange={(e) => setPeriodId(Number(e.target.value))}
                className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
              >
                <option value="" disabled>
                  {t.detail_choose_period_label}
                </option>
                {selectedPlan.periods.map((period) => (
                  <option key={period.id} value={period.id}>
                    {period.duration_days} {t.detail_days_short} — {period.price} ₽
                  </option>
                ))}
              </select>
            </>
          )}
          <button
            type="button"
            onClick={submitCreate}
            disabled={pending || planId === null || periodId === null}
            className={primaryBtnClass}
          >
            {t.detail_confirm_button}
          </button>
          </MenuReveal>
        )}
      </MenuPresence>

      {error && <p className="mt-3 text-xs text-accent-bright">{error}</p>}
    </Card>
    </Can>
  );
}
