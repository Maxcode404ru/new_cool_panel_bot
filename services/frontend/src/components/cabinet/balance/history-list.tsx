import { PaymentPageLink } from "@/components/cabinet/balance/payment-page-link";
import { formatDateTime, formatRub } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Pagination } from "@/components/cabinet/pagination";
import type { Translations, Locale } from "@/lib/i18n";
import type { BalanceHistoryItem, BalanceHistoryStatus } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { isInternalPaymentOperation } from "@/lib/internal-payment";
import { historyPaymentUuid } from "@/lib/payment-page";
import { formatBalanceHistoryAmount } from "@/lib/balance-history-amount";
import { paymentMethodDisplayLabel } from "@/lib/payment-method-utils";
import { balanceRefundLabelKey, isBalanceHistoryCredit, isBalanceRefundProvider } from "@/lib/balance-history-display";

interface HistoryListProps {
  items: BalanceHistoryItem[];
  total: number;
  page: number;
  pageSize: number;
  t: Translations["balance"];
  lang: Locale;
}

const PROVIDER_LABEL: Partial<Record<BalanceHistoryItem["provider"], string>> = {
  heleket: "Heleket",
  platega: "Platega",
  moxin: "Moxin",
  "2328pay": "2328pay",
  cispay: "cisPay",
  anore: "Anore",
  rollypay: "RollyPay",
  stars: "Telegram Stars",
  telegram_stars: "Telegram Stars",
  balance: "BALANCE",
  promo: "Промокод",
  gift: "GIFT",
};

const HISTORY_SOURCE_LABEL: Record<NonNullable<BalanceHistoryItem["history_source"]>, string> = {
  balance: "BALANCE",
  promo: "PROMO",
  cashback: "CASHBACK",
  bonus: "BONUS",
  support: "SUPPORT",
  referral_reward: "CASHBACK / BONUS",
};

function badgeProps(status: BalanceHistoryStatus): { className: string } {
  switch (status) {
    case "completed":
      return { className: "text-green-500 border-green-500/30 bg-green-500/10" };
    case "processing":
    case "pending":
      return { className: "text-amber-500 border-amber-500/30 bg-amber-500/10" };
    case "refunded":
      return { className: "" };
    default:
      return { className: "text-accent-bright border-accent-bright/30 bg-accent-bright/10" };
  }
}

function promoTitle(item: BalanceHistoryItem, t: Translations["balance"], lang: Locale): string {
  if (item.promo_type === "full_plan") {
    const planName = (lang === "ru" ? item.promo_plan_name_ru : item.promo_plan_name_en) ?? "";
    return `${t.promo_row_plan_title_prefix} ${planName}`.trim();
  }
  if (item.promo_type === "discount") {
    return `${t.promo_row_discount_title_prefix} ${item.promo_discount_percent ?? ""}%`.trim();
  }
  return t.promo_row_title;
}

function promoAmountLabel(item: BalanceHistoryItem, t: Translations["balance"]): string {
  switch (item.promo_type) {
    case "balance_topup":
      return `+${formatRub(item.amount)}`;
    case "subscription_days":
    case "full_plan":
      return item.promo_days ? `+${item.promo_days} ${t.promo_days_suffix}` : "—";
    case "discount":
      return item.promo_discount_percent ? `-${item.promo_discount_percent}%` : "—";
    default:
      return "—";
  }
}

function balanceRefundTitle(item: BalanceHistoryItem, t: Translations["balance"]): string {
  const key = balanceRefundLabelKey(item.provider);
  return key ? t[key] : "";
}

function historySourceLabel(item: BalanceHistoryItem, t: Translations["balance"]): string {
  if (isBalanceRefundProvider(item.provider)) return balanceRefundTitle(item, t);
  if (item.provider === "gift") return t.gift_activation_source;
  if (item.history_source) return HISTORY_SOURCE_LABEL[item.history_source];
  if (item.provider === "balance") return HISTORY_SOURCE_LABEL.balance;
  if (item.provider === "promo" && item.promo_type === "balance_topup") {
    return HISTORY_SOURCE_LABEL.promo;
  }
  return PROVIDER_LABEL[item.provider] ?? item.provider;
}

export function HistoryList({ items, total, page, pageSize, t, lang }: HistoryListProps) {
  const statusLabels: Record<BalanceHistoryStatus, string> = {
    pending: t.badge_pending,
    processing: t.badge_processing,
    completed: t.badge_completed,
    failed: t.badge_failed,
    refunded: t.badge_refunded,
  };

  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.history_heading}</h2>

      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.history_empty}</p>
      ) : (
        <>
          <div className="space-y-2 mb-4">
            {items.map((item) => {
              const { className } = badgeProps(item.status);
              const isPromo = item.provider === "promo";
              const isBalancePromo = isPromo && item.promo_type === "balance_topup";
              const isRefund = isBalanceRefundProvider(item.provider);
              const isGiftPurchase = item.payment_type === "gift";
              const isGiftActivation = item.provider === "gift" && item.payment_type === "subscription";
              const isSubscription = item.payment_type === "subscription" && !isGiftActivation && !isRefund;
              const typeLabel = isPromo
                ? promoTitle(item, t, lang)
                : isRefund
                  ? balanceRefundTitle(item, t)
                  : isGiftPurchase
                    ? `${t.gift_payment_prefix} ${item.plan_name ?? ""}`.trim()
                    : isGiftActivation
                      ? `${t.gift_activation_prefix} ${item.plan_name ?? ""}`.trim()
                      : isSubscription
                        ? `${t.subscription_payment_prefix} ${item.plan_name ?? ""}`
                        : t.balance_topup_label;
              const method = item.history_source || item.provider === "balance" || isPromo || isGiftActivation || isRefund
                ? null
                : paymentMethodDisplayLabel(item.payment_method_display, item.payment_method);
              const sourceLabel = historySourceLabel(item, t);
              const isInternalOperation = isInternalPaymentOperation(item);
              const isBalanceCredit = isBalanceHistoryCredit(item);
              const paymentPageUuid = isInternalOperation ? null : historyPaymentUuid(item);

              return (
                <div
                  key={item.uuid ?? `${item.history_source ?? item.provider}:${item.payment_type}:${item.id}`}
                  className="flex flex-col gap-2.5 bg-background/40 border border-border rounded-lg px-3 py-2.5 text-sm sm:flex-row sm:items-start sm:justify-between sm:gap-3"
                >
                  <div className="w-full min-w-0 sm:flex-1">
                    {isSubscription && item.plan_name ? (
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5 font-medium">
                        <span className="shrink-0">{t.subscription_payment_prefix}</span>
                        <PlanName
                          name={item.plan_name}
                          planId={item.plan_id}
                          iconRevision={item.plan_icon_revision}
                          className="min-w-0 text-sm font-medium"
                        />
                      </div>
                    ) : (
                      <div className="font-medium truncate">{typeLabel}</div>
                    )}
                    {!isRefund && (
                      <div className="text-xs text-muted-foreground truncate">
                        {isPromo && !isBalancePromo ? `${t.promo_code_prefix} ${item.promo_code}` : sourceLabel}
                        {!isPromo && method && method !== sourceLabel && ` · ${method}`}
                      </div>
                    )}
                    {isBalancePromo && item.promo_code && (
                      <div className="text-xs text-muted-foreground truncate">
                        {t.promo_code_prefix} {item.promo_code}
                      </div>
                    )}
                    <div className="text-xs text-muted-foreground">{formatDateTime(item.created_at, lang)}</div>
                    {item.external_id && (
                      <div className="text-[11px] text-muted-foreground/70 font-mono truncate" title={item.external_id}>
                        {t.external_id_prefix} {item.external_id}
                      </div>
                    )}
                  </div>
                  <div className="flex w-full flex-col gap-1.5 sm:w-auto sm:shrink-0 sm:items-end">
                    <div className="flex items-center justify-between gap-3 sm:flex-col sm:items-end">
                      <Badge variant="muted" className={className}>
                        {statusLabels[item.status]}
                      </Badge>
                      <span className="font-semibold whitespace-nowrap">
                        {isPromo
                          ? promoAmountLabel(item, t)
                          : isGiftActivation
                            ? t.gift_activation_free
                            : `${isBalanceCredit ? "+" : ""}${formatBalanceHistoryAmount(item, lang)}`}
                      </span>
                    </div>
                    {paymentPageUuid !== null && (
                      <PaymentPageLink
                        paymentUuid={paymentPageUuid}
                        paymentUrl={item.payment_url ?? null}
                        className="self-end text-[11px] text-accent-bright hover:opacity-80 whitespace-nowrap"
                      >
                        {t.payment_link_button}
                      </PaymentPageLink>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          <Pagination
            basePath="/balance"
            page={page}
            pageSize={pageSize}
            total={total}
            prevLabel={t.pagination_prev}
            nextLabel={t.pagination_next}
            pageLabel={t.pagination_page_label}
            ofLabel={t.pagination_of_label}
          />
        </>
      )}
    </Card>
  );
}
