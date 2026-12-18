"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Pagination } from "@/components/cabinet/pagination";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { formatDateTime } from "@/lib/format";
import { messageWithErrorNumber } from "@/lib/error-number";
import { SUBSCRIPTION_ABUSE_PATH, subscriptionAbuseHref } from "@/lib/subscription-abuse-query";
import type { Locale, Translations } from "@/lib/i18n";
import type {
  SubscriptionAbuseAction,
  SubscriptionAbuseAlert,
  SubscriptionAbuseAlertList,
  SubscriptionAbuseStatus,
} from "@/lib/api";

const PAGE_SIZE = 20;

interface SubscriptionAbusePanelProps {
  list: SubscriptionAbuseAlertList | null;
  statusFilter: SubscriptionAbuseStatus | "all";
  t: Translations["admin_subscription_abuse"];
  lang: Locale;
  basePath?: string;
  extraParams?: Record<string, string>;
}

function statusLabel(status: SubscriptionAbuseStatus, t: Translations["admin_subscription_abuse"]): string {
  switch (status) {
    case "open": return t.status_open;
    case "blocked": return t.status_blocked;
    case "blocked_until": return t.status_blocked_until;
    case "reissued": return t.status_reissued;
    case "dismissed": return t.status_dismissed;
    case "resolved": return t.status_resolved;
  }
}

function actionLabel(action: string | null, t: Translations["admin_subscription_abuse"]): string {
  if (!action) return t.action_none;
  if (action === "ban") return t.action_ban;
  if (action === "ban_7d") return t.action_ban_7d;
  if (action === "ban_30d") return t.action_ban_30d;
  if (action.startsWith("ban_") && action.endsWith("d")) {
    return t.action_ban_period.replace("{days}", action.slice(4, -1));
  }
  if (action === "reissue") return t.action_reissue;
  if (action === "dismiss") return t.action_dismiss;
  if (action === "user_missing") return t.action_user_missing;
  return action;
}

export function SubscriptionAbusePanel({
  list,
  statusFilter,
  t,
  lang,
  basePath = SUBSCRIPTION_ABUSE_PATH,
  extraParams,
}: SubscriptionAbusePanelProps) {
  const router = useRouter();
  const [pending, setPending] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function act(alert: SubscriptionAbuseAlert, action: SubscriptionAbuseAction, durationDays?: number) {
    const destructive = action === "ban" || action === "ban_period" || action === "reissue";
    if (destructive && !window.confirm(t.confirm_action)) return;

    setPending(`${alert.id}:${action}`);
    setError(null);
    setNotice(null);
    try {
      const response = await fetch(`/api/cabinet/admin/subscription-abuse/${alert.id}/action`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action,
          ...(action === "ban_period" ? { duration_days: durationDays } : {}),
        }),
      });
      const body = await response.json().catch(() => null) as
        | (SubscriptionAbuseAlert & { detail?: unknown; error?: unknown; error_number?: unknown })
        | null;
      if (!response.ok || !body || typeof body.id !== "number") {
        const detail = typeof body?.detail === "string" ? body.detail : typeof body?.error === "string" ? body.error : "";
        const message = t.action_error_by_code[detail as keyof typeof t.action_error_by_code] ?? t.action_error;
        setError(messageWithErrorNumber(message, body?.error_number));
        return;
      }

      setNotice(
        t.action_success
          .replace("{id}", String(body.id))
          .replace("{status}", statusLabel(body.status, t))
          .replace("{action}", actionLabel(body.action, t))
      );
      router.refresh();
    } catch {
      setError(t.action_error);
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t.heading}</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.description}</p>
        </div>
        <label className="text-xs text-muted-foreground">
          <span className="mb-1.5 block">{t.filter_label}</span>
          <select
            value={statusFilter}
            onChange={(event) => router.push(subscriptionAbuseHref(event.target.value as SubscriptionAbuseStatus | "all", 1, basePath, extraParams))}
            className="bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
          >
            <option value="open">{t.status_open}</option>
            {(["blocked", "blocked_until", "reissued", "dismissed", "resolved"] as const).map((status) => (
              <option key={status} value={status}>{statusLabel(status, t)}</option>
            ))}
            <option value="all">{t.filter_all}</option>
          </select>
        </label>
      </div>

      {notice && <p className="rounded-lg border border-green-500/30 bg-green-500/10 px-3 py-2 text-sm text-green-500">{notice}</p>}
      {error && <p className="rounded-lg border border-accent-bright/30 bg-accent-bright/10 px-3 py-2 text-sm text-accent-bright">{error}</p>}

      {list === null ? (
        <Card padding="sm"><p className="text-sm text-muted-foreground">{t.unavailable}</p></Card>
      ) : list.items.length === 0 ? (
        <Card padding="sm"><p className="text-sm text-muted-foreground">{t.empty}</p></Card>
      ) : (
        <div className="space-y-3">
          {list.items.map((alert) => (
            <AbuseAlertRow
              key={alert.id}
              alert={alert}
              t={t}
              lang={lang}
              pending={pending}
              onAct={act}
            />
          ))}
        </div>
      )}

      {list && list.total > list.page_size && (
        <Pagination
          basePath={basePath}
          page={list.page}
          pageSize={list.page_size || PAGE_SIZE}
          total={list.total}
          prevLabel={t.pagination_prev}
          nextLabel={t.pagination_next}
          pageLabel={t.pagination_page}
          ofLabel={t.pagination_of}
          extraParams={{ ...extraParams, status: statusFilter }}
        />
      )}
    </div>
  );
}

interface AbuseAlertRowProps {
  alert: SubscriptionAbuseAlert;
  t: Translations["admin_subscription_abuse"];
  lang: Locale;
  pending: string | null;
  onAct: (alert: SubscriptionAbuseAlert, action: SubscriptionAbuseAction, durationDays?: number) => void;
}

function AbuseAlertRow({ alert, t, lang, pending, onAct }: AbuseAlertRowProps) {
  const [durationDays, setDurationDays] = useState(7);
  const open = alert.status === "open";
  const busy = pending?.startsWith(`${alert.id}:`) ?? false;

  return (
    <Card padding="sm" className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">#{alert.id}</span>
            <Badge variant={open ? "accent" : "muted"}>{statusLabel(alert.status, t)}</Badge>
            {alert.username && <span className="text-xs text-muted-foreground">@{alert.username}</span>}
          </div>
          <div className="mt-1 text-sm font-medium">
            {alert.display_name}
            {alert.telegram_id != null && (
              <span className="ml-2 text-xs font-normal text-muted-foreground">Telegram ID: {alert.telegram_id}</span>
            )}
            <span className="ml-2 text-xs font-normal text-muted-foreground">user #{alert.user_id}</span>
          </div>
          <div className="mt-1 text-xs text-muted-foreground">
            {t.plan_label}: {alert.current_plan_name ?? "—"}
          </div>
        </div>
        <div className="text-right text-xs text-muted-foreground">
          <div className="text-sm font-semibold text-foreground">{alert.ip_count} / {alert.device_limit}</div>
          <div>{t.ip_count_label}</div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-1 text-xs text-muted-foreground sm:grid-cols-2">
        <div>{t.detected_label}: {formatDateTime(alert.detected_at, lang)}</div>
        <div>{t.notified_label}: {alert.notified_at ? formatDateTime(alert.notified_at, lang) : "—"}</div>
        <div>{t.action_label}: {actionLabel(alert.action, t)}</div>
        <div>{t.resolved_label}: {alert.resolved_at ? formatDateTime(alert.resolved_at, lang) : "—"}</div>
      </div>

      {open && (
        <Can permission="admin.database.security.manage">
        <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
          <button type="button" disabled={busy} onClick={() => onAct(alert, "ban")} className={buttonVariants({ variant: "ghost", size: "xs", className: "px-2 py-1 text-xs hover:text-accent-bright" })}>
            {t.button_ban}
          </button>
          <div className="flex items-center gap-1.5">
            <input
              type="number"
              min={1}
              max={3650}
              value={durationDays}
              onChange={(event) => setDurationDays(Math.min(3650, Math.max(1, Math.floor(Number(event.target.value)) || 1)))}
              aria-label={t.duration_label}
              className="w-20 bg-background/60 border border-border rounded-md px-2 py-1 text-xs focus:outline-hidden focus:border-accent-mid"
            />
            <button type="button" disabled={busy} onClick={() => onAct(alert, "ban_period", durationDays)} className={buttonVariants({ variant: "ghost", size: "xs", className: "px-2 py-1 text-xs hover:text-accent-bright" })}>
              {t.button_ban_period}
            </button>
          </div>
          <button type="button" disabled={busy} onClick={() => onAct(alert, "reissue")} className={buttonVariants({ variant: "ghost", size: "xs", className: "px-2 py-1 text-xs hover:text-accent-bright" })}>
            {t.button_reissue}
          </button>
          <button type="button" disabled={busy} onClick={() => onAct(alert, "dismiss")} className={buttonVariants({ variant: "ghost", size: "xs", className: "px-2 py-1 text-xs" })}>
            {t.button_dismiss}
          </button>
        </div>
        </Can>
      )}
    </Card>
  );
}
