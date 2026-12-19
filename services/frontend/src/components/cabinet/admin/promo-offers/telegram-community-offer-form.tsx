"use client";

import { useState } from "react";
import type {
  AdminPlan,
  AdminTelegramCommunityOffer,
  AdminTelegramCommunityOfferInput,
} from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface TelegramCommunityOfferFormProps {
  initialOffer: AdminTelegramCommunityOffer;
  plans: AdminPlan[] | null;
  lang: Locale;
  t: Translations["admin_promo_offers"];
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function safeDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (detail === undefined || detail === null) return null;
  try {
    return JSON.stringify(detail);
  } catch {
    return String(detail);
  }
}

function safeHttpsUrl(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

export function TelegramCommunityOfferForm({ initialOffer, plans, lang, t }: TelegramCommunityOfferFormProps) {
  const [offer, setOffer] = useState(initialOffer);
  const [enabled, setEnabled] = useState(initialOffer.enabled);
  const [chatId, setChatId] = useState(initialOffer.chat_id ?? "");
  const [communityName, setCommunityName] = useState(initialOffer.community_name ?? "");
  const [joinUrl, setJoinUrl] = useState(initialOffer.join_url ?? "");
  const [discountPercent, setDiscountPercent] = useState(String(initialOffer.discount_percent));
  const [planIds, setPlanIds] = useState(initialOffer.plan_ids);
  const benefitsSupported = Object.prototype.hasOwnProperty.call(initialOffer, "benefits")
    && initialOffer.benefits !== undefined;
  const [discountEnabled, setDiscountEnabled] = useState(initialOffer.benefits?.discount_enabled ?? true);
  const [freeSubscriptionEnabled, setFreeSubscriptionEnabled] = useState(
    initialOffer.benefits?.free_subscription !== null && initialOffer.benefits?.free_subscription !== undefined
  );
  const [freePlanId, setFreePlanId] = useState<number | null>(initialOffer.benefits?.free_subscription?.plan_id ?? null);
  const [freeDays, setFreeDays] = useState(String(initialOffer.benefits?.free_subscription?.duration_days ?? 1));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function togglePlan(planId: number, checked: boolean) {
    setPlanIds((current) => checked
      ? [...new Set([...current, planId])].sort((a, b) => a - b)
      : current.filter((id) => id !== planId));
    setSaved(false);
    setError(null);
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsedDiscount = Number(discountPercent);
    if (!Number.isInteger(parsedDiscount) || parsedDiscount < 1 || parsedDiscount > 100) {
      setError(t.validation_error);
      return;
    }

    const parsedFreeDays = Number(freeDays);
    if (benefitsSupported && freeSubscriptionEnabled && (
      freePlanId === null || !plans?.some((plan) => plan.id === freePlanId && plan.is_active) ||
      !Number.isInteger(parsedFreeDays) || parsedFreeDays < 1 || parsedFreeDays > 365
    )) {
      setError(t.free_subscription_validation_error);
      return;
    }
    if (enabled && discountEnabled && planIds.length === 0) {
      setError(t.discount_plans_validation_error);
      return;
    }

    const input: AdminTelegramCommunityOfferInput = {
      enabled,
      chat_id: chatId.trim() || null,
      community_name: communityName.trim() || null,
      join_url: joinUrl.trim() || null,
      discount_percent: parsedDiscount,
      plan_ids: [...planIds].sort((a, b) => a - b),
      ...(benefitsSupported ? {
        benefits: {
          discount_enabled: discountEnabled,
          free_subscription: freeSubscriptionEnabled && freePlanId !== null
            ? { plan_id: freePlanId, duration_days: parsedFreeDays }
            : null,
        },
      } : {}),
    };

    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/promo-offers/telegram-community", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
      const body = await response.json().catch(() => null) as (AdminTelegramCommunityOffer & { detail?: unknown; error?: unknown }) | null;
      if (!response.ok || !body || (benefitsSupported && body.benefits === undefined)) {
        const detail = safeDetail(body?.detail);
        setError(detail ?? (benefitsSupported && body ? t.benefits_save_error : t.save_error));
        setEnabled(offer.enabled);
        return;
      }

      setOffer(body);
      setEnabled(body.enabled);
      setChatId(body.chat_id ?? "");
      setCommunityName(body.community_name ?? "");
      setJoinUrl(body.join_url ?? "");
      setDiscountPercent(String(body.discount_percent));
      setPlanIds(body.plan_ids);
      setDiscountEnabled(body.benefits?.discount_enabled ?? true);
      setFreeSubscriptionEnabled(body.benefits?.free_subscription != null);
      setFreePlanId(body.benefits?.free_subscription?.plan_id ?? null);
      setFreeDays(String(body.benefits?.free_subscription?.duration_days ?? 1));
      setSaved(true);
    } catch {
      setError(t.save_error);
      setEnabled(offer.enabled);
    } finally {
      setPending(false);
    }
  }

  const resolvedJoinUrl = safeHttpsUrl(offer.resolved_join_url);

  return (
    <form onSubmit={(event) => void save(event)} className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3 mb-5">
          <div>
            <h2 className="text-base font-semibold mb-1">{t.heading}</h2>
            <p className="text-sm text-muted-foreground max-w-2xl">{t.description}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge variant={offer.enabled ? "default" : "accent"} className={offer.enabled ? "text-green-500 border-green-500/30 bg-green-500/10" : ""}>
              {offer.enabled ? t.enabled_status : t.disabled_status}
            </Badge>
            <Badge variant={offer.ready ? "default" : "accent"} className={offer.ready ? "text-green-500 border-green-500/30 bg-green-500/10" : ""}>
              {offer.ready ? t.ready_status : t.not_ready_status}
            </Badge>
          </div>
        </div>

        <div className="space-y-4">
          <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 p-3">
            <div>
              <p className="text-sm font-medium">{t.enabled_label}</p>
              <p className="text-xs text-muted-foreground mt-0.5">{t.enabled_hint}</p>
            </div>
            <Switch checked={enabled} onCheckedChange={(value) => { setEnabled(value); setSaved(false); setError(null); }} disabled={pending} ariaLabel={t.enabled_label} />
          </div>

          <label className="block">
            <span className="text-xs text-muted-foreground block mb-1.5">{t.chat_id_label}</span>
            <input value={chatId} onChange={(event) => { setChatId(event.target.value); setSaved(false); setError(null); }} maxLength={64} className={inputClass()} disabled={pending} />
          </label>

          {benefitsSupported && (
            <div className="space-y-4 rounded-lg border border-border bg-background/40 p-3">
              <h3 className="text-sm font-semibold">{t.benefits_heading}</h3>
              <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 p-3">
                <div>
                  <p className="text-sm font-medium">{t.discount_enabled_label}</p>
                  <p className="mt-0.5 text-xs text-muted-foreground">{t.discount_enabled_hint}</p>
                </div>
                <Switch
                  checked={discountEnabled}
                  onCheckedChange={(value) => { setDiscountEnabled(value); setSaved(false); setError(null); }}
                  disabled={pending}
                  ariaLabel={t.discount_enabled_label}
                />
              </div>

              <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 p-3">
                <div>
                  <p className="text-sm font-medium">{t.free_subscription_enabled_label}</p>
                  <p className="mt-0.5 text-xs text-muted-foreground">{t.free_subscription_enabled_hint}</p>
                </div>
                <Switch
                  checked={freeSubscriptionEnabled}
                  onCheckedChange={(value) => { setFreeSubscriptionEnabled(value); setSaved(false); setError(null); }}
                  disabled={pending}
                  ariaLabel={t.free_subscription_enabled_label}
                />
              </div>

              <p className="text-xs text-muted-foreground">{t.benefits_simultaneous_hint}</p>
            </div>
          )}

          {discountEnabled && (
            <>
              <label className="block">
                <span className="text-xs text-muted-foreground block mb-1.5">{t.discount_percent_label}</span>
                <div className="relative">
                  <input type="number" min={1} max={100} step={1} value={discountPercent} onChange={(event) => { setDiscountPercent(event.target.value); setSaved(false); setError(null); }} className={`${inputClass()} pr-8`} disabled={pending} />
                  <span className="absolute right-3 top-1/2 -translate-y-1/2 text-sm text-muted-foreground">%</span>
                </div>
              </label>
              <div>
                <span className="text-xs text-muted-foreground block mb-1.5">{t.plans_label}</span>
                {!plans || plans.length === 0 ? (
                  <p className="text-sm text-muted-foreground">{t.plans_unavailable}</p>
                ) : (
                  <div className="space-y-2">
                    {plans.map((plan) => {
                      const name = (lang === "ru" ? plan.name_ru : plan.name_en) || plan.name_ru || plan.name_en || `#${plan.id}`;
                      return (
                        <div key={plan.id} className="flex items-center justify-between gap-3 rounded-lg border border-border bg-background/40 px-3 py-2.5">
                          <span className="min-w-0 text-sm text-foreground">
                            {name}
                            {!plan.is_active && <span className="text-xs text-muted-foreground"> — {t.plan_disabled}</span>}
                          </span>
                          <Switch
                            checked={planIds.includes(plan.id)}
                            onCheckedChange={(checked) => togglePlan(plan.id, checked)}
                            disabled={pending}
                            ariaLabel={t.plan_toggle_label.replace("{plan}", name)}
                          />
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          )}

          {benefitsSupported && freeSubscriptionEnabled && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <label className="block">
                <span className="text-xs text-muted-foreground block mb-1.5">{t.free_plan_label}</span>
                <select
                  value={freePlanId ?? ""}
                  onChange={(event) => { setFreePlanId(event.target.value ? Number(event.target.value) : null); setSaved(false); setError(null); }}
                  className={inputClass()}
                  disabled={pending || !plans || plans.length === 0}
                >
                  <option value="">{t.free_plan_placeholder}</option>
                  {plans?.map((plan) => {
                    const name = (lang === "ru" ? plan.name_ru : plan.name_en) || plan.name_ru || plan.name_en || `#${plan.id}`;
                    return <option key={plan.id} value={plan.id}>{name}{!plan.is_active ? ` — ${t.plan_disabled}` : ""}</option>;
                  })}
                </select>
              </label>
              <label className="block">
                <span className="text-xs text-muted-foreground block mb-1.5">{t.free_days_label}</span>
                <input
                  type="number"
                  min={1}
                  max={365}
                  step={1}
                  value={freeDays}
                  onChange={(event) => { setFreeDays(event.target.value); setSaved(false); setError(null); }}
                  className={inputClass()}
                  disabled={pending}
                />
              </label>
            </div>
          )}

          {!benefitsSupported && (
            <p className="rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs text-muted-foreground" role="note">
              {t.free_subscription_backend_required}
            </p>
          )}

          <label className="block">
            <span className="text-xs text-muted-foreground block mb-1.5">{t.community_name_label}</span>
            <input value={communityName} onChange={(event) => { setCommunityName(event.target.value); setSaved(false); setError(null); }} maxLength={128} className={inputClass()} disabled={pending} />
            <span className="text-[11px] text-muted-foreground mt-1 block">{t.community_name_hint}</span>
          </label>

          <label className="block">
            <span className="text-xs text-muted-foreground block mb-1.5">{t.join_url_label}</span>
            <input type="url" value={joinUrl} onChange={(event) => { setJoinUrl(event.target.value); setSaved(false); setError(null); }} maxLength={512} className={inputClass()} disabled={pending} />
            <span className="text-[11px] text-muted-foreground mt-1 block">{t.join_url_hint}</span>
          </label>

        </div>
      </Card>

      <Card>
        <h2 className="text-base font-semibold mb-3">{t.resolved_heading}</h2>
        <div className="space-y-3 text-sm">
          <div>
            <p className="text-xs text-muted-foreground mb-1">{t.resolved_name_label}</p>
            <p className="break-words">{offer.resolved_community_name || t.value_unavailable}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground mb-1">{t.resolved_url_label}</p>
            {resolvedJoinUrl ? (
              <a href={resolvedJoinUrl} target="_blank" rel="noopener noreferrer" className="break-all text-accent-bright hover:underline">
                {offer.resolved_join_url}
              </a>
            ) : (
              <p className="break-words">{t.value_unavailable}</p>
            )}
          </div>
          <p className="text-xs text-muted-foreground">{t.resolved_hint}</p>
        </div>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Can permission="admin.marketing.promos.manage">
          <Button type="submit" size="sm" disabled={pending}>{pending ? t.saving : t.save_button}</Button>
        </Can>
        {saved && <span className="text-xs text-green-500" role="status">{t.saved_notice}</span>}
        {error && <p className="text-xs text-accent-bright" role="alert">{error}</p>}
      </div>
    </form>
  );
}
