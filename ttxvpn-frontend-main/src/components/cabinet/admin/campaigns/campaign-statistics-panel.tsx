"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Users, TrendingUp, CreditCard, Percent, ReceiptText } from "lucide-react";
import { ProviderIcon } from "@/components/ui/provider-icon";
import { QrModal } from "@/components/cabinet/qr-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { IconsaxCopy, IconsaxScanBarcode } from "@/components/ui/iconsax-link-icons";
import { CampaignActivityChart, type CampaignActivityRange } from "@/components/cabinet/admin/campaigns/campaign-activity-chart";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card } from "@/components/ui/card";
import type { AdminCampaignCapabilities, AdminCampaignStatistics, AdminCampaignUsersPage, AdminCampaignUser } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { formatDateTime, formatRub } from "@/lib/format";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";

interface CampaignStatisticsPanelProps {
  campaignId: number;
  campaignCreatedAt: string | null;
  initialStats: AdminCampaignStatistics | null;
  capabilities: AdminCampaignCapabilities | null;
  lang: Locale;
  t: Translations["admin_campaigns"];
}

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "https://vpn.twentur.com";
const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME;

function localDateValue(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function displayMoney(amount: string, lang: Locale): string {
  const value = Number(amount);
  if (!Number.isFinite(value)) return formatRub(0);
  return new Intl.NumberFormat(lang === "ru" ? "ru-RU" : "en-US", {
    style: "currency",
    currency: "RUB",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function methodLabel(method: string | null, t: Translations["admin_campaigns"]): string {
  if (!method) return t.unknown_registration_method;
  const known = t[`registration_method_${method}` as keyof typeof t];
  return typeof known === "string" ? known : method;
}

function userStatusLabel(user: AdminCampaignUser, t: Translations["admin_campaigns"]): string {
  return user.status === "balance_topped_up" ? t.user_status_topped_up : t.user_status_registered;
}

export function CampaignStatisticsPanel({ campaignId, campaignCreatedAt, initialStats, capabilities, lang, t }: CampaignStatisticsPanelProps) {
  const [stats, setStats] = useState(initialStats);
  const [range, setRange] = useState<CampaignActivityRange>("all");
  const [timeZone, setTimeZone] = useState("UTC");
  const [startDate, setStartDate] = useState(campaignCreatedAt ? localDateValue(new Date(campaignCreatedAt)) : "");
  const [endDate, setEndDate] = useState(localDateValue(new Date()));
  const [statsLoading, setStatsLoading] = useState(!initialStats);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [usersOpen, setUsersOpen] = useState(false);
  const [usersPage, setUsersPage] = useState<AdminCampaignUsersPage | null>(null);
  const [usersPageNumber, setUsersPageNumber] = useState(1);
  const [usersLoading, setUsersLoading] = useState(false);
  const [usersError, setUsersError] = useState<string | null>(null);
  const { copied, showCopied } = useCopyFeedback<"web" | "bot">();
  const [qrUrl, setQrUrl] = useState<string | null>(null);

  const featureEnabled = (capabilities?.feature_version ?? 0) >= 1;
  const campaign = stats?.campaign ?? initialStats?.campaign;
  const webLink = campaign?.label ? `${SITE_URL.replace(/\/$/, "")}/c/${campaign.label}` : null;
  const botLink = campaign?.label && BOT_USERNAME
    ? `https://t.me/${BOT_USERNAME}?start=c_${campaign.label}`
    : null;
  const chart = stats?.chart;
  const minDate = useMemo(
    () => campaignCreatedAt ? localDateValue(new Date(campaignCreatedAt)) : "",
    [campaignCreatedAt],
  );

  useEffect(() => {
    const resolved = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (resolved) setTimeZone(resolved);
  }, []);

  useEffect(() => {
    if (!featureEnabled || (range === "custom" && (!startDate || !endDate || startDate > endDate))) return;
    const params = new URLSearchParams({ range, time_zone: timeZone });
    if (range === "custom") {
      params.set("start_date", startDate);
      params.set("end_date", endDate);
    }
    const controller = new AbortController();
    setStatsLoading(true);
    setStatsError(null);
    fetch(`/api/cabinet/admin/campaigns/${campaignId}/statistics?${params.toString()}`, { signal: controller.signal })
      .then(async (response) => {
        const body: unknown = await response.json().catch(() => null);
        if (!response.ok) throw body;
        return body as AdminCampaignStatistics;
      })
      .then((next) => setStats(next))
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setStatsError(t.statistics_unavailable);
      })
      .finally(() => {
        if (!controller.signal.aborted) setStatsLoading(false);
      });
    return () => controller.abort();
  }, [campaignId, endDate, featureEnabled, range, startDate, timeZone, t.statistics_unavailable]);

  useEffect(() => {
    if (!usersOpen || !featureEnabled) return;
    const controller = new AbortController();
    setUsersLoading(true);
    setUsersError(null);
    fetch(`/api/cabinet/admin/campaigns/${campaignId}/users?page=${usersPageNumber}&page_size=10`, { signal: controller.signal })
      .then(async (response) => {
        const body: unknown = await response.json().catch(() => null);
        if (!response.ok) throw body;
        return body as AdminCampaignUsersPage;
      })
      .then(setUsersPage)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setUsersError(t.users_unavailable);
      })
      .finally(() => {
        if (!controller.signal.aborted) setUsersLoading(false);
      });
    return () => controller.abort();
  }, [campaignId, featureEnabled, t.users_unavailable, usersOpen, usersPageNumber]);

  async function copyLink(value: string, kind: "web" | "bot") {
    try {
      await navigator.clipboard.writeText(value);
      showCopied(kind);
    } catch {
      setStatsError(t.copy_error);
    }
  }

  if (!featureEnabled) {
    return <Card><p className="text-sm text-muted-foreground">{t.backend_update_required}</p></Card>;
  }

  if (!stats && statsLoading) {
    return <Card><p className="text-sm text-muted-foreground" role="status">{t.loading_statistics}</p></Card>;
  }

  if (!stats || !campaign) {
    return <Card><p className="text-sm text-muted-foreground" role="alert">{statsError ?? t.statistics_unavailable}</p></Card>;
  }

  const summary = stats;
  const summaryItems = [
    { label: t.summary_registrations, value: summary.registration_count.toLocaleString(lang), icon: Users },
    { label: t.summary_revenue, value: displayMoney(summary.revenue_rub, lang), icon: TrendingUp },
    { label: t.summary_payers, value: summary.plan_payers_count.toLocaleString(lang), icon: CreditCard },
    { label: t.summary_conversion, value: `${Number(summary.conversion_percent).toLocaleString(lang, { maximumFractionDigits: 2 })}%`, icon: Percent },
  ];

  function handleRangeChange(nextRange: CampaignActivityRange) {
    if (nextRange === "custom") {
      const today = localDateValue(new Date());
      setStartDate((current) => current || minDate || today);
      setEndDate((current) => current || today);
    }
    setRange(nextRange);
  }

  function handleCustomRangeChange(nextStart: string, nextEnd: string) {
    if (nextStart) setStartDate(nextStart < minDate ? minDate : nextStart);
    if (nextEnd) setEndDate(nextEnd > localDateValue(new Date()) ? localDateValue(new Date()) : nextEnd);
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-xs text-muted-foreground">{t.campaign_links_heading}</p>
            <p className="mt-1 break-all text-sm font-medium">{campaign.name}</p>
            {campaign.label && <code className="mt-1 inline-block rounded border border-border bg-background/50 px-1.5 py-0.5 text-xs text-muted-foreground">{campaign.label}</code>}
          </div>
          <Link href="/admin/marketing/ad-campaigns" className={buttonVariants({ variant: "secondary", size: "xs" })}>
            <ChevronLeft size={15} />{t.back_to_campaigns}
          </Link>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-2">
          {webLink && <CampaignLinkRow label={t.web_link_label} value={webLink} copied={copied === "web"} copyLabel={copied === "web" ? t.copied_label : t.copy_link_button} qrLabel={t.open_qr_button} onCopy={() => void copyLink(webLink, "web")} onQr={() => setQrUrl(webLink)} />}
          {botLink && <CampaignLinkRow label={t.bot_link_label} value={botLink} copied={copied === "bot"} copyLabel={copied === "bot" ? t.copied_label : t.copy_link_button} qrLabel={t.open_qr_button} onCopy={() => void copyLink(botLink, "bot")} onQr={() => setQrUrl(botLink)} />}
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {summaryItems.map(({ label, value, icon: Icon }) => (
          <Card key={label} padding="md">
            <div className="flex items-center gap-2 text-xs text-muted-foreground"><Icon size={15} aria-hidden="true" />{label}</div>
            <p className="mt-2 break-words text-2xl font-bold tabular-nums">{value}</p>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card padding="md">
          <div className="flex items-center gap-2 text-sm font-semibold"><ReceiptText size={16} />{t.detail_heading}</div>
          <p className="mt-3 text-xs text-muted-foreground">{t.average_check_label}</p>
          <p className="mt-1 text-lg font-semibold tabular-nums">{displayMoney(summary.average_check_rub, lang)}</p>
          <p className="mt-1 text-xs text-muted-foreground">{t.external_payments_label.replace("{count}", summary.external_payment_count.toLocaleString(lang))}</p>
        </Card>

        <Card padding="md">
          <h2 className="text-sm font-semibold">{t.registration_methods_heading}</h2>
          {stats.registration_methods.length === 0 ? <p className="mt-3 text-xs text-muted-foreground">{t.no_statistics}</p> : (
            <ul className="mt-3 space-y-2">
              {stats.registration_methods.map((item) => (
                <li key={item.registration_method ?? "unknown"} className="flex items-center justify-between gap-2 text-sm">
                  <span className="inline-flex min-w-0 items-center gap-2 truncate text-muted-foreground">
                    <ProviderIcon provider={item.registration_method ?? ""} size={18} />
                    {methodLabel(item.registration_method, t)}
                  </span>
                  <span className="shrink-0 font-medium tabular-nums">{item.registration_count.toLocaleString(lang)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card padding="md">
          <h2 className="text-sm font-semibold">{t.payment_methods_heading}</h2>
          {stats.top_payment_methods.length === 0 ? <p className="mt-3 text-xs text-muted-foreground">{t.no_statistics}</p> : (
            <ul className="mt-3 space-y-3">
              {stats.top_payment_methods.slice(0, 5).map((item, index) => (
                <li key={`${item.payment_provider}-${item.payment_method ?? "unknown"}`} className="flex items-start justify-between gap-3 text-sm">
                  <span className="flex min-w-0 gap-2">
                    <span className="w-4 shrink-0 text-xs text-muted-foreground">{index + 1}.</span>
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{item.payment_method_display ?? item.payment_method ?? t.unknown_payment_method}</span>
                      <span className="block truncate text-xs text-muted-foreground">{item.payment_provider}</span>
                    </span>
                  </span>
                  <span className="shrink-0 text-right text-xs tabular-nums text-muted-foreground">
                    <span className="block font-medium text-foreground">{displayMoney(item.revenue_rub, lang)}</span>
                    {t.payments_count_label.replace("{count}", item.payment_count.toLocaleString(lang))}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {statsError && <p className="text-sm text-accent-bright" role="alert">{statsError}</p>}
      <CampaignActivityChart
        range={range}
        points={chart?.points ?? []}
        startDate={startDate}
        endDate={endDate}
        minDate={minDate}
        loading={statsLoading}
        locale={lang}
        t={t}
        onRangeChange={handleRangeChange}
        onCustomRangeChange={handleCustomRangeChange}
      />

      <Card className="p-0">
        <details
          open={usersOpen}
          onToggle={(event) => {
            const open = event.currentTarget.open;
            setUsersOpen(open);
            if (open && !usersPage) setUsersPageNumber(1);
          }}
        >
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-4 sm:px-5 [&::-webkit-details-marker]:hidden">
            <span className="min-w-0">
              <span className="block text-sm font-semibold">{t.campaign_users_heading}</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">{t.campaign_users_description.replace("{count}", summary.registration_count.toLocaleString(lang))}</span>
            </span>
            <span className="shrink-0 rounded-lg border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">{usersOpen ? t.collapse_button : t.expand_button}</span>
          </summary>
          {usersOpen && (
            <div className="space-y-3 border-t border-border p-3 sm:p-4">
              {usersError && <p className="text-sm text-accent-bright" role="alert">{usersError}</p>}
              {usersLoading && <p className="text-sm text-muted-foreground" role="status">{t.loading_users}</p>}
              {!usersLoading && usersPage && usersPage.items.length === 0 && <p className="text-sm text-muted-foreground">{t.no_campaign_users}</p>}
              {usersPage && usersPage.items.length > 0 && (
                <div className="space-y-2">
                  {usersPage.items.map((user) => <CampaignUserRow key={user.user_id} user={user} lang={lang} t={t} />)}
                </div>
              )}
              {usersPage && usersPage.total_pages > 1 && (
                <div className="flex items-center justify-between gap-3 pt-1">
                  <span className="text-xs text-muted-foreground">{t.page_of_label.replace("{page}", String(usersPage.page)).replace("{pages}", String(usersPage.total_pages))}</span>
                  <div className="flex gap-2">
                    <button type="button" disabled={usersLoading || usersPage.page <= 1} onClick={() => setUsersPageNumber((page) => Math.max(1, page - 1))} className={buttonVariants({ variant: "secondary", size: "xs" })} aria-label={t.previous_page}><ChevronLeft size={15} />{t.previous_page}</button>
                    <button type="button" disabled={usersLoading || usersPage.page >= usersPage.total_pages} onClick={() => setUsersPageNumber((page) => page + 1)} className={buttonVariants({ variant: "secondary", size: "xs" })} aria-label={t.next_page}>{t.next_page}<ChevronRight size={15} /></button>
                  </div>
                </div>
              )}
            </div>
          )}
        </details>
      </Card>

      <ModalPresence>
        {qrUrl && <QrModal url={qrUrl} heading={t.qr_modal_heading} alt={t.qr_alt} copyLabel={t.copy_link_button} copiedLabel={t.copied_label} closeLabel={t.close_button} onClose={() => setQrUrl(null)} />}
      </ModalPresence>
    </div>
  );
}

function CampaignLinkRow({
  label,
  value,
  copied,
  copyLabel,
  qrLabel,
  onCopy,
  onQr,
}: {
  label: string;
  value: string;
  copied: boolean;
  copyLabel: string;
  qrLabel: string;
  onCopy: () => void;
  onQr: () => void;
}) {
  return (
    <div className="min-w-0 rounded-lg border border-border bg-background/30 p-3">
      <p className="mb-2 text-xs text-muted-foreground">{label}</p>
      <div className="flex min-w-0 items-center gap-2">
        <code className="min-w-0 flex-1 truncate text-xs">{value}</code>
        <button type="button" onClick={onCopy} className={buttonVariants({ variant: "secondary", size: "xs", className: copied ? "copy-outline shrink-0 border-transparent" : "shrink-0" })} aria-label={copyLabel} title={copyLabel}>
          {copied && <CopyOutline />}
          <IconsaxCopy size={15} />
        </button>
        <button type="button" onClick={onQr} className={buttonVariants({ variant: "secondary", size: "xs", className: "shrink-0" })} aria-label={qrLabel} title={qrLabel}>
          <IconsaxScanBarcode size={15} />
        </button>
      </div>
    </div>
  );
}

function CampaignUserRow({ user, lang, t }: { user: AdminCampaignUser; lang: Locale; t: Translations["admin_campaigns"] }) {
  const toppedUp = user.status === "balance_topped_up";
  const knownProvider = ["telegram", "google", "yandex", "discord", "github"].includes(user.registration_method ?? "");
  return (
    <Link
      href={`/admin/database/users/${user.user_id}`}
      className={`flex flex-col gap-3 rounded-lg border px-3 py-3 transition-colors sm:flex-row sm:items-center sm:justify-between ${toppedUp ? "border-green-500/30 bg-green-500/[0.06] hover:bg-green-500/[0.1]" : "border-border bg-background/30 hover:bg-background/60"}`}
    >
      <span className="flex min-w-0 items-center gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-border bg-background/60">
          {knownProvider ? <ProviderIcon provider={user.registration_method ?? ""} size={20} /> : <span className="text-xs font-semibold text-muted-foreground">?</span>}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium">{user.display_name || t.unknown_user}</span>
          <span className={`mt-0.5 inline-flex rounded-lg border px-2 py-0.5 text-[11px] ${toppedUp ? "border-green-500/30 bg-green-500/[0.1] text-green-500" : "border-border bg-background/60 text-muted-foreground"}`}>{userStatusLabel(user, t)}</span>
        </span>
      </span>
      <span className="flex shrink-0 flex-row-reverse items-center justify-between gap-4 pl-12 text-left sm:flex-col sm:items-end sm:gap-0 sm:pl-0 sm:text-right">
        <span className="text-sm font-medium tabular-nums">{formatRub(user.total_topups_rub)}</span>
        <span className="text-xs text-muted-foreground">{formatDateTime(user.registered_at, lang)}</span>
      </span>
    </Link>
  );
}
