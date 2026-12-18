import Link from "next/link";
import { PublicPlanLocations } from "@/components/public/public-plan-locations";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { formatBytes, formatCurrency, formatDays } from "@/lib/format";
import { planLocationCount, planMinimumPrice } from "@/lib/public-plans";
import type { CabinetPlan } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";

interface PublicPlanCardProps {
  plan: CabinetPlan;
  lang: Locale;
  t: Translations["public_site"]["pricing"];
}

export function PublicPlanCard({ plan, lang, t }: PublicPlanCardProps) {
  const minimumPrice = planMinimumPrice(plan);
  const locationCount = planLocationCount(plan);
  const periods = plan.periods.slice(0, 4);
  const discount = typeof plan.discount_percent === "number" && plan.discount_percent > 0
    ? plan.discount_percent
    : null;
  const next = encodeURIComponent("/subscription/manage");

  return (
    <Card className="flex h-full flex-col">
      <div className="mb-1 flex min-w-0 items-start justify-between gap-2">
        <h2 className="min-w-0 text-base font-semibold">{plan.display_name ?? plan.name}</h2>
        <div className="flex shrink-0 flex-wrap justify-end gap-1.5">
          {plan.plan_type === "trial" && <Badge variant="muted">{t.trial}</Badge>}
          {plan.plan_type === "daily" && <Badge variant="muted">{t.daily}</Badge>}
          {discount !== null && (
            <Badge variant="accent">
              {t.discount.replace("{percent}", String(discount))}
            </Badge>
          )}
        </div>
      </div>

      <p className="mb-4 text-2xl font-semibold text-accent-bright tabular-nums">
        {plan.periods.length > 1 && <span className="mr-1 text-sm font-normal text-muted-foreground">{t.from} </span>}
        {formatCurrency(minimumPrice, lang, null)}
      </p>

      <dl className="space-y-1.5 text-sm text-muted-foreground">
        <div className="flex justify-between gap-3">
          <dt>{t.traffic}</dt>
          <dd className="text-right text-foreground">
            {plan.traffic_limit_bytes === null ? t.unlimited : formatBytes(plan.traffic_limit_bytes)}
          </dd>
        </div>
        <div className="flex justify-between gap-3">
          <dt>{t.devices}</dt>
          <dd className="text-right text-foreground">{plan.device_limit}</dd>
        </div>
        {locationCount > 0 && (
          <div className="flex justify-between gap-3">
            <dt>{t.locations}</dt>
            <dd className="text-right text-foreground">{(Array.isArray(plan.locations) || Array.isArray(plan.location_groups)) ? <PublicPlanLocations locations={plan.locations ?? []} groups={plan.location_groups ?? null} label={t.locations} close={lang === "ru" ? "Закрыть" : "Close"} /> : locationCount}</dd>
          </div>
        )}
      </dl>

      {periods.length > 0 && (
        <div className="mt-4 border-t border-border/60 pt-3">
          <p className="mb-2 text-xs font-medium text-muted-foreground">{t.periods}</p>
          <ul className="space-y-1 text-xs text-muted-foreground">
            {periods.map((period) => (
              <li key={period.id} className="flex justify-between gap-3">
                <span>{formatDays(period.duration_days, lang)}</span>
                <span className="text-foreground">{formatCurrency(period.price, lang, null)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-auto pt-5">
        <Link
          href={`/login?next=${next}`}
          className={buttonVariants({ variant: "primary", size: "sm", className: "w-full" })}
        >
          {t.choose}
        </Link>
        <p className="mt-2 text-center text-xs text-muted-foreground">{t.login_hint}</p>
      </div>
    </Card>
  );
}
