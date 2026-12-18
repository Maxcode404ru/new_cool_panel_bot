"use client";

import { useState } from "react";
import Link from "next/link";
import { formatDateTime } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminPromoCode } from "@/lib/api";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface PromoCodeListProps {
  promoCodes: AdminPromoCode[] | null;
  lang: Locale;
  t: Translations["admin_promo_codes"];
}

function typeBadgeLabel(type: AdminPromoCode["promo_type"], t: Translations["admin_promo_codes"]): string {
  switch (type) {
    case "balance_topup":
      return t.type_badge_balance_topup;
    case "subscription_days":
      return t.type_badge_subscription_days;
    case "full_plan":
      return t.type_badge_full_plan;
    case "discount":
      return t.type_badge_discount;
  }
}

function detailSummary(promo: AdminPromoCode, t: Translations["admin_promo_codes"]): string | null {
  switch (promo.promo_type) {
    case "balance_topup":
      return promo.balance_amount ? `+${parseFloat(promo.balance_amount).toFixed(2)} ₽` : null;
    case "subscription_days":
      return promo.subscription_days ? `+${promo.subscription_days} ${t.days_suffix}` : null;
    case "full_plan":
      return promo.plan_duration_days ? `${promo.plan_duration_days} ${t.days_suffix}` : null;
    case "discount": {
      if (!promo.discount_percent) return null;
      const duration = promo.discount_duration_hours
        ? `, ${promo.discount_duration_hours} ${t.hours_suffix}`
        : `, ${t.discount_duration_unlimited}`;
      return `-${promo.discount_percent}%${duration}`;
    }
  }
}

export function PromoCodeList({ promoCodes, lang, t }: PromoCodeListProps) {
  const [items, setItems] = useState(promoCodes ?? []);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function toggleActive(promo: AdminPromoCode) {
    setPending(promo.id);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/promo-codes/${promo.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: !promo.is_active }),
      });
      if (!res.ok) throw new Error("toggle failed");
      const updated: AdminPromoCode = await res.json();
      setItems((prev) => prev.map((p) => (p.id === promo.id ? updated : p)));
    } catch {
      setError(t.action_error);
    } finally {
      setPending(null);
    }
  }

  async function remove(promo: AdminPromoCode) {
    if (!window.confirm(t.delete_confirm)) return;
    setPending(promo.id);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/promo-codes/${promo.id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("delete failed");
      setItems((prev) => prev.filter((p) => p.id !== promo.id));
    } catch {
      setError(t.action_error);
    } finally {
      setPending(null);
    }
  }

  if (promoCodes === null) {
    return <p className="text-sm text-muted-foreground">{t.list_unavailable}</p>;
  }
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.empty_list}</p>;
  }

  return (
    <div className="space-y-2">
      {error && <p className="text-sm text-accent-bright">{error}</p>}
      {items.map((promo) => {
        const expired = new Date(promo.expires_at).getTime() < Date.now();
        const detail = detailSummary(promo, t);
        return (
          <div key={promo.id} className="bg-muted/90 border border-border rounded-lg p-4">
            <div className="flex items-start justify-between gap-3 flex-wrap">
              <div className="min-w-0">
                <div className="flex items-center gap-2 mb-1 flex-wrap">
                  <span className="text-xs text-muted-foreground">#{promo.id}</span>
                  <Badge variant="default">{typeBadgeLabel(promo.promo_type, t)}</Badge>
                  {!promo.is_active && <Badge variant="accent">{t.status_disabled}</Badge>}
                  {promo.is_active && expired && <Badge variant="accent">{t.status_expired}</Badge>}
                </div>
                <div className="text-sm font-semibold font-mono truncate">{promo.code}</div>
                <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                  {detail && <span>{detail}</span>}
                  <span>
                    {t.uses_label}: {promo.uses_count} / {promo.max_uses === 0 ? t.uses_unlimited : promo.max_uses}
                  </span>
                  <span>
                    {t.expires_label}: {formatDateTime(promo.expires_at, lang)}
                  </span>
                </div>
              </div>
              <Can permission="admin.marketing.promos.manage">
                <div className="flex items-center gap-1 shrink-0">
                  <Link
                    href={`/admin/marketing/promo-codes/${promo.id}/edit`}
                    className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
                    aria-label={t.edit_button}
                  >
                    {t.edit_button}
                  </Link>
                  <button
                    type="button"
                    onClick={() => toggleActive(promo)}
                    disabled={pending === promo.id}
                    aria-label={promo.is_active ? t.disable_button : t.enable_button}
                    className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50"
                  >
                    {promo.is_active ? t.disable_button : t.enable_button}
                  </button>
                  <button
                    type="button"
                    onClick={() => remove(promo)}
                    disabled={pending === promo.id}
                    aria-label={t.delete_button}
                    className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
                  >
                    {t.delete_button}
                  </button>
                </div>
              </Can>
            </div>
          </div>
        );
      })}
    </div>
  );
}
