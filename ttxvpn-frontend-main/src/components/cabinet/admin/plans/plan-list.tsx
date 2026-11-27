"use client";

import { useState } from "react";
import Link from "next/link";
import { formatRub } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminPlan } from "@/lib/api";
import { PlanName } from "@/components/cabinet/subscription/plan-name";

interface PlanListProps {
  plans: AdminPlan[] | null;
  lang: Locale;
  t: Translations["admin_plans"];
}

function typeBadgeLabel(type: AdminPlan["plan_type"], t: Translations["admin_plans"]): string {
  if (type === "trial") return t.type_badge_trial;
  if (type === "daily") return t.type_badge_daily;
  return t.type_badge_periodic;
}

function priceSummary(plan: AdminPlan, t: Translations["admin_plans"]): string | null {
  if (plan.plan_type === "daily") {
    return plan.daily_price ? formatRub(plan.daily_price) : null;
  }
  if (plan.plan_type === "periodic") {
    const prices = plan.periods.map((p) => parseFloat(p.price)).filter((n) => !Number.isNaN(n));
    if (prices.length === 0) return t.no_periods;
    return `${t.price_from} ${formatRub(Math.min(...prices))}`;
  }
  return null;
}

export function PlanList({ plans, lang, t }: PlanListProps) {
  const [items, setItems] = useState(plans ?? []);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function toggleActive(plan: AdminPlan) {
    setPending(plan.id);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/plans/${plan.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: !plan.is_active }),
      });
      if (!res.ok) throw new Error("toggle failed");
      const updated: AdminPlan = await res.json();
      setItems((prev) => prev.map((p) => (p.id === plan.id ? updated : p)));
    } catch {
      setError(t.action_error);
    } finally {
      setPending(null);
    }
  }

  async function remove(plan: AdminPlan) {
    if (!window.confirm(t.delete_confirm)) return;
    setPending(plan.id);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/plans/${plan.id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("delete failed");
      setItems((prev) => prev.filter((p) => p.id !== plan.id));
    } catch {
      setError(t.action_error);
    } finally {
      setPending(null);
    }
  }

  if (plans === null) {
    return <p className="text-sm text-muted-foreground">{t.list_unavailable}</p>;
  }
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.empty_list}</p>;
  }

  return (
    <div className="space-y-2">
      {error && <p className="text-sm text-accent-bright">{error}</p>}
      {items.map((plan) => {
        const name = lang === "ru" ? plan.name_ru : plan.name_en;
        const price = priceSummary(plan, t);
        return (
          <div key={plan.id} className="bg-muted/90 border border-border rounded-lg p-4">
            <div className="flex items-start justify-between gap-3 flex-wrap">
              <div className="min-w-0">
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-xs text-muted-foreground">#{plan.id}</span>
                  <Badge variant={plan.plan_type === "trial" ? "muted" : "default"}>
                    {typeBadgeLabel(plan.plan_type, t)}
                  </Badge>
                  {!plan.is_active && <Badge variant="accent">{t.status_disabled}</Badge>}
                  {plan.is_archived && <Badge variant="muted">{t.status_archived}</Badge>}
                </div>
                <div className="text-sm font-semibold"><PlanName name={name || "—"} planId={plan.id} iconRevision={plan.icon_revision} /></div>
                <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                  {price && <span>{price}</span>}
                  {plan.device_addon_price_per_30_days && (
                    <span>
                      {t.device_addon_price_label}: {formatRub(plan.device_addon_price_per_30_days)}
                    </span>
                  )}
                  {plan.traffic_addon_enabled && plan.traffic_addon_price_per_gb && (
                    <span>
                      {t.traffic_addon_price_label}: {formatRub(plan.traffic_addon_price_per_gb)}
                    </span>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-end gap-1 shrink-0">
                <Link
                  href={`/admin/commerce/plans/${plan.id}/edit`}
                  className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
                  aria-label={t.edit_button}
                >
                  {t.edit_button}
                </Link>
                <button
                  type="button"
                  onClick={() => toggleActive(plan)}
                  disabled={pending === plan.id}
                  aria-label={plan.is_active ? t.disable_button : t.enable_button}
                  className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50"
                >
                  {plan.is_active ? t.disable_button : t.enable_button}
                </button>
                <button
                  type="button"
                  onClick={() => remove(plan)}
                  disabled={pending === plan.id}
                  aria-label={t.delete_button}
                  className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
                >
                  {t.delete_button}
                </button>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
