"use client";

import { useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { formatDateTime, formatRub } from "@/lib/format";
import type { Locale, Translations } from "@/lib/i18n";
import type {
  AdminBalanceAdjustmentMode,
  AdminBalanceFilter,
  AdminUserBalanceResponse,
} from "@/lib/api";
import { isInternalPaymentOperation } from "@/lib/internal-payment";
import { historyPaymentUuid, paymentPagePath } from "@/lib/payment-page";
import { paymentMethodDisplayLabel } from "@/lib/payment-method-utils";
import { isBalanceRefundProvider } from "@/lib/balance-history-display";

interface AdminUserBalanceTabProps {
  userId: number;
  initialBalance: string;
  initialData: AdminUserBalanceResponse | null;
  lang: Locale;
  t: Translations["admin_users"];
}

const FILTERS: Array<{ value: AdminBalanceFilter; key: "detail_balance_filter_all" | "detail_balance_filter_confirmed" | "detail_balance_filter_cancelled" | "detail_balance_filter_processing"; tone: string }> = [
  { value: "all", key: "detail_balance_filter_all", tone: "border-border bg-foreground/[0.04] text-foreground" },
  { value: "confirmed", key: "detail_balance_filter_confirmed", tone: "border-green-500/50 bg-green-500/10 text-green-400" },
  { value: "cancelled", key: "detail_balance_filter_cancelled", tone: "border-red-500/50 bg-red-500/10 text-red-400" },
  { value: "processing", key: "detail_balance_filter_processing", tone: "border-amber-500/50 bg-amber-500/10 text-amber-300" },
];

const PROVIDER_LABELS: Record<string, string> = {
  heleket: "Heleket",
  platega: "Platega",
  moxin: "Moxin",
  "2328pay": "2328pay",
  cispay: "cisPay",
  anore: "Anore",
  rollypay: "RollyPay",
  stars: "Telegram Stars",
  telegram_stars: "Telegram Stars",
  balance: "Balance",
  promo: "Промокод",
};

function providerLabel(value: string, lang: Locale): string {
  const normalized = value.toLowerCase();
  if (normalized === "balance") return lang === "ru" ? "Баланс" : "Balance";
  if (normalized === "promo") return lang === "ru" ? "Промокод" : "Promo code";
  if (normalized === "gift") return lang === "ru" ? "Подарок" : "Gift";
  if (normalized === "stars_refund") return lang === "ru" ? "Возврат Stars на баланс" : "Stars refund to balance";
  if (normalized === "gift_refund") return lang === "ru" ? "Возврат за подарок" : "Gift refund";
  return PROVIDER_LABELS[normalized] ?? value;
}

function operationAmount(mode: string | null, amount: string): string {
  if (mode === "add") return `+${formatRub(amount)}`;
  if (mode === "deduct") return `−${formatRub(amount)}`;
  if (mode === "set") return `→ ${formatRub(amount)}`;
  return formatRub(amount);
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

export function AdminUserBalanceTab({ userId, initialBalance, initialData, lang, t }: AdminUserBalanceTabProps) {
  const [data, setData] = useState(initialData);
  const [balance, setBalance] = useState(initialData?.balance ?? initialBalance);
  const [filter, setFilter] = useState<AdminBalanceFilter>("all");
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<AdminBalanceAdjustmentMode>("add");
  const [amount, setAmount] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadRequestId = useRef(0);

  async function load(nextFilter = filter, nextPage = page) {
    const requestId = ++loadRequestId.current;
    setLoading(true);
    setError(null);
    try {
      const query = new URLSearchParams({ status: nextFilter, page: String(nextPage), page_size: "20" });
      const response = await fetch(`/api/cabinet/admin/users/${userId}/balance?${query}`);
      if (!response.ok) throw new Error("balance history unavailable");
      const result = await response.json() as AdminUserBalanceResponse;
      if (requestId !== loadRequestId.current) return;
      setData(result);
      setBalance(result.balance);
      setFilter(nextFilter);
      setPage(nextPage);
    } catch {
      if (requestId === loadRequestId.current) setError(t.detail_balance_load_error);
    } finally {
      if (requestId === loadRequestId.current) setLoading(false);
    }
  }

  async function submitAdjustment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalizedAmount = amount.trim().replace(",", ".");
    const parsed = Number(normalizedAmount);
    if (!/^\d{1,10}(?:\.\d{1,2})?$/.test(normalizedAmount) || !Number.isFinite(parsed) || parsed < 0 || (mode !== "set" && parsed === 0)) {
      setError(t.detail_balance_amount_error);
      return;
    }

    setBusy(true);
    setError(null);
    try {
      const response = await fetch(`/api/cabinet/admin/users/${userId}/balance/adjust`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, amount: normalizedAmount, comment: comment.trim() || null }),
      });
      if (!response.ok) throw new Error("balance adjustment failed");
      const result = await response.json() as { balance: string };
      setBalance(result.balance);
      setAmount("");
      setComment("");
      await load(filter, 1);
    } catch {
      setError(t.detail_balance_adjust_error);
    } finally {
      setBusy(false);
    }
  }

  function selectFilter(next: AdminBalanceFilter) {
    if (next === filter) return;
    void load(next, 1);
  }

  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div className="space-y-5">
      <Card>
        <h2 className="mb-4 text-base font-semibold">{t.detail_balance_heading}</h2>
        <div className="mb-5 flex items-center justify-between gap-4 rounded-lg border border-border bg-background/50 px-4 py-3">
          <span className="text-sm text-muted-foreground">{t.detail_balance_current_label}</span>
          <span className="text-lg font-semibold text-accent-bright">{formatRub(balance)}</span>
        </div>

        <Can permission="admin.database.balance">
          <form onSubmit={submitAdjustment} className="space-y-4">
          <div className="grid grid-cols-3 gap-2">
            {(["add", "deduct", "set"] as const).map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={mode === value}
                onClick={() => setMode(value)}
                className={`rounded-lg border px-3 py-2 text-sm transition-colors ${mode === value ? "border-accent-bright/60 bg-accent-bright/10 text-foreground" : "border-border bg-background/40 text-muted-foreground hover:text-foreground"}`}
              >
                {t[`detail_balance_mode_${value}`]}
              </button>
            ))}
          </div>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">{t.detail_balance_amount_label}</span>
            <input
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              inputMode="decimal"
              placeholder="0.00"
              maxLength={13}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-foreground outline-none focus:border-accent-bright/60"
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">{t.detail_balance_comment_label}</span>
            <textarea
              value={comment}
              onChange={(event) => setComment(event.target.value)}
              maxLength={500}
              rows={2}
              className="w-full resize-y rounded-lg border border-border bg-background px-3 py-2 text-foreground outline-none focus:border-accent-bright/60"
            />
          </label>
          <button type="submit" disabled={busy} className={buttonVariants({ variant: "primary", className: "w-full" })}>
            {busy ? t.detail_balance_saving : t.detail_balance_submit}
          </button>
        </form>
        </Can>
      </Card>

      <section className="space-y-3">
        <h2 className="text-base font-semibold">{t.detail_balance_stats_heading}</h2>
        {data ? (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Card padding="md">
                <p className="text-xs text-muted-foreground">{t.detail_balance_total_topups}</p>
                <p className="mt-1 text-xl font-semibold text-accent-bright">{formatRub(data.stats.confirmed_topups)}</p>
              </Card>
              <Card padding="md">
                <p className="text-xs text-muted-foreground">{t.detail_balance_created_payments}</p>
                <p className="mt-1 text-xl font-semibold">{data.stats.created_payments.toLocaleString(lang)}</p>
              </Card>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Card padding="md">
                <h3 className="mb-3 text-sm font-semibold">{t.detail_balance_top_providers}</h3>
                <TopList entries={data.stats.top_providers} kind="provider" lang={lang} empty={t.detail_balance_stats_empty} />
              </Card>
              <Card padding="md">
                <h3 className="mb-3 text-sm font-semibold">{t.detail_balance_top_methods}</h3>
                <TopList entries={data.stats.top_methods} kind="method" lang={lang} empty={t.detail_balance_stats_empty} />
              </Card>
            </div>
          </>
        ) : (
          <Card><p className="text-sm text-muted-foreground">{t.detail_balance_load_error}</p></Card>
        )}
      </section>

      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold">{t.detail_balance_history_heading}</h2>
          <div className="flex flex-wrap gap-2" role="group" aria-label={t.detail_balance_history_heading}>
            {FILTERS.map((entry) => (
              <button
                key={entry.value}
                type="button"
                aria-pressed={filter === entry.value}
                onClick={() => selectFilter(entry.value)}
                disabled={loading || busy}
                className={`rounded-lg border px-3 py-1.5 text-xs transition-colors ${entry.tone} ${filter === entry.value ? "ring-1 ring-foreground/20" : "opacity-75 hover:opacity-100"}`}
              >
                {t[entry.key]}
              </button>
            ))}
          </div>
        </div>

        {error && <p role="alert" className="mb-3 text-sm text-accent-bright">{error}</p>}
        {loading ? (
          <p className="py-6 text-center text-sm text-muted-foreground">{t.detail_balance_loading}</p>
        ) : !data || data.items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">{t.detail_balance_history_empty}</p>
        ) : (
          <div className="space-y-2">
            {data.items.map((item) => {
              const statusLabel = item.status === "completed"
                ? t.detail_balance_status_confirmed
                : item.status === "failed" || item.status === "cancelled"
                  ? t.detail_balance_status_cancelled
                  : item.status === "refunded"
                    ? t.detail_balance_status_refunded
                    : t.detail_balance_status_processing;
              const tone = item.status === "completed"
                ? "text-green-400 border-green-500/40 bg-green-500/10"
                : item.status === "failed" || item.status === "cancelled"
                  ? "text-red-400 border-red-500/40 bg-red-500/10"
                  : item.status === "refunded"
                    ? "text-slate-300 border-slate-500/40 bg-slate-500/10"
                    : "text-amber-300 border-amber-500/40 bg-amber-500/10";
              const isInternalOperation = isInternalPaymentOperation(item);
              const isRefunded = item.status === "refunded";
              const paymentPageUuid = isInternalOperation ? null : historyPaymentUuid(item);
              const providerUrl = isInternalOperation || isRefunded ? null : safeHttpsUrl(item.provider_payment_url);
              const isPositiveRefund = isBalanceRefundProvider(item.provider) && !item.amount.startsWith("-");
              const amountLabel = isPositiveRefund
                ? `+${formatRub(item.amount)}`
                : operationAmount(item.adjustment_mode, item.amount);

              return (
                <article key={`${item.type}-${item.id}`} className="flex flex-col gap-3 rounded-lg border border-border bg-background/40 px-3 py-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium">{item.description || (item.type === "admin_adjustment" ? t.detail_balance_admin_adjustment : item.type === "promo" ? t.detail_balance_promo : t.detail_balance_payment)}</span>
                      {item.is_admin_action && <Badge variant="muted" className="border-purple-400/40 bg-purple-400/10 text-purple-300">{t.detail_balance_admin_action}</Badge>}
                      <Badge variant="muted" className={tone}>{statusLabel}</Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      {item.provider ? providerLabel(item.provider, lang) : t.detail_balance_admin_adjustment}
                      {item.payment_method ? ` · ${paymentMethodDisplayLabel(item.payment_method_display, item.payment_method)}` : ""}
                      {` · ${formatDateTime(item.created_at, lang)}`}
                    </p>
                    {item.is_admin_action && item.admin_comment && (
                      <p className="whitespace-pre-wrap break-words text-xs text-purple-200/80">{t.detail_balance_comment_prefix}: {item.admin_comment}</p>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-col items-start gap-2 sm:items-end">
                    <span className="text-sm font-semibold">{amountLabel}</span>
                    <div className="flex flex-wrap gap-2">
                      {paymentPageUuid !== null && (
                        <Link href={paymentPagePath(paymentPageUuid)} className="rounded-md border border-border bg-foreground/[0.04] px-2.5 py-1 text-[11px] text-foreground hover:bg-foreground/[0.08]">
                          {t.detail_balance_payment_page}
                        </Link>
                      )}
                      {providerUrl && (
                        <a href={providerUrl} target="_blank" rel="noopener noreferrer" className="rounded-md border border-border bg-foreground/[0.04] px-2.5 py-1 text-[11px] text-foreground hover:bg-foreground/[0.08]">
                          {t.detail_balance_provider_page}
                        </a>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        {data && data.total > 20 && (
          <div className="mt-4 flex items-center justify-between border-t border-border pt-4 text-xs text-muted-foreground">
            <button type="button" disabled={page <= 1 || loading || busy} onClick={() => void load(filter, page - 1)} className="disabled:opacity-40">{t.pagination_prev}</button>
            <span>{t.pagination_page_label} {page} / {totalPages}</span>
            <button type="button" disabled={page >= totalPages || loading || busy} onClick={() => void load(filter, page + 1)} className="disabled:opacity-40">{t.pagination_next}</button>
          </div>
        )}
      </Card>
    </div>
  );
}

function TopList({ entries, kind, lang, empty }: { entries: Array<{ name: string; display_name?: string | null; count: number; total_amount: string }>; kind: "provider" | "method"; lang: Locale; empty: string }) {
  if (entries.length === 0) return <p className="text-xs text-muted-foreground">{empty}</p>;
  return (
    <ol className="space-y-2">
      {entries.slice(0, 3).map((entry, index) => (
        <li key={entry.name} className="flex items-center justify-between gap-3 text-xs">
          <span className="min-w-0 truncate text-muted-foreground">{index + 1}. {kind === "provider" ? providerLabel(entry.name, lang) : paymentMethodDisplayLabel(entry.display_name, entry.name)}</span>
          <span className="shrink-0 text-right">{entry.count.toLocaleString(lang)} · {formatRub(entry.total_amount)}</span>
        </li>
      ))}
    </ol>
  );
}
