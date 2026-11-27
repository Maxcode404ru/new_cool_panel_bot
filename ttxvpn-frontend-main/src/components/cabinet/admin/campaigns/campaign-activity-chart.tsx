"use client";

import { useId, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Translations } from "@/lib/i18n";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card } from "@/components/ui/card";

export type CampaignActivityRange = "today" | "week" | "month" | "all" | "custom";

export interface CampaignActivityPoint {
  bucket_start_at: string;
  registration_count: number;
  balance_topups_rub: string;
}

interface CampaignActivityLabels {
  activity_heading: string;
  range_today: string;
  range_week: string;
  range_month: string;
  range_all: string;
  range_custom: string;
  registrations_label: string;
  topups_label: string;
  empty_activity: string;
  custom_start_label: string;
  custom_end_label: string;
  loading_activity: string;
  registrations_unit: string;
}

interface CampaignActivityChartProps {
  range: CampaignActivityRange;
  points: CampaignActivityPoint[];
  startDate: string;
  endDate: string;
  minDate: string;
  loading: boolean;
  locale: "ru" | "en";
  t: Translations["admin_campaigns"] & CampaignActivityLabels;
  onRangeChange: (range: CampaignActivityRange) => void;
  onCustomRangeChange: (startDate: string, endDate: string) => void;
}

interface ChartPoint {
  timestamp: number;
  label: string;
  registrations: number;
  topups: number;
  x: number;
  registrationY: number;
  topupY: number;
}

const WIDTH = 960;
const HEIGHT = 340;
const PLOT = { left: 58, right: 876, top: 18, bottom: 284 };
const GRID_STEPS = 4;
const REGISTRATION_COLOR = "var(--color-blue-400)";
const TOPUP_COLOR = "var(--color-green-500)";
const GRID_COLOR = "var(--color-border)";
const MUTED_COLOR = "var(--color-muted-foreground)";
const RANGE_OPTIONS = ["today", "week", "month", "all", "custom"] as const;

function niceCeiling(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const fraction = value / power;
  const niceFraction = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
  return niceFraction * power;
}

function localDateValue(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function dateLabel(timestamp: number, locale: "ru" | "en", hourly: boolean, longRange: boolean): string {
  const formatter = new Intl.DateTimeFormat(locale === "ru" ? "ru-RU" : "en-US", hourly
    ? { hour: "2-digit", minute: "2-digit" }
    : { day: "numeric", month: "short", ...(longRange ? { year: "2-digit" } : {}) });
  return formatter.format(new Date(timestamp));
}

function formatCount(value: number, locale: "ru" | "en"): string {
  return new Intl.NumberFormat(locale === "ru" ? "ru-RU" : "en-US", {
    maximumFractionDigits: 0,
  }).format(value);
}

function formatRubles(value: number, locale: "ru" | "en", compact = false): string {
  return new Intl.NumberFormat(locale === "ru" ? "ru-RU" : "en-US", {
    style: "currency",
    currency: "RUB",
    notation: compact ? "compact" : "standard",
    maximumFractionDigits: compact ? 1 : 2,
    minimumFractionDigits: compact ? 0 : 2,
  }).format(value);
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function rangeLabel(range: CampaignActivityRange, t: CampaignActivityChartProps["t"]): string {
  switch (range) {
    case "today": return t.range_today;
    case "week": return t.range_week;
    case "month": return t.range_month;
    case "all": return t.range_all;
    case "custom": return t.range_custom;
  }
}

export function CampaignActivityChart({
  range,
  points,
  startDate,
  endDate,
  minDate,
  loading,
  locale,
  t,
  onRangeChange,
  onCustomRangeChange,
}: CampaignActivityChartProps) {
  const id = useId().replace(/:/g, "");
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const dateInputClass = "w-full min-w-0 rounded-md border border-border bg-background/60 px-3 py-2 text-sm focus:border-accent-mid focus:outline-hidden";
  const validPoints = points.flatMap((point) => {
    const timestamp = new Date(point.bucket_start_at).getTime();
    const registrations = Number(point.registration_count);
    const topups = Number(point.balance_topups_rub);
    if (!Number.isFinite(timestamp)) return [];
    return [{
      timestamp,
      registrations: Number.isFinite(registrations) ? Math.max(0, registrations) : 0,
      topups: Number.isFinite(topups) ? Math.max(0, topups) : 0,
    }];
  }).sort((a, b) => a.timestamp - b.timestamp);

  const maxRegistrations = Math.max(4, niceCeiling(Math.max(0, ...validPoints.map((point) => point.registrations))));
  const maxTopups = niceCeiling(Math.max(0, ...validPoints.map((point) => point.topups)));
  const lastTimestamp = validPoints.at(-1)?.timestamp ?? 0;
  const firstTimestamp = validPoints[0]?.timestamp ?? lastTimestamp;
  const span = lastTimestamp - firstTimestamp;
  const hourly = range === "today" || (range === "custom" && span <= 36 * 60 * 60 * 1000);
  const longRange = span >= 330 * 24 * 60 * 60 * 1000;

  const chartPoints: ChartPoint[] = validPoints.map((point, index) => {
    const x = validPoints.length <= 1
      ? (PLOT.left + PLOT.right) / 2
      : PLOT.left + (index / (validPoints.length - 1)) * (PLOT.right - PLOT.left);
    return {
      ...point,
      label: dateLabel(point.timestamp, locale, hourly, longRange),
      x,
      registrationY: PLOT.bottom - (point.registrations / maxRegistrations) * (PLOT.bottom - PLOT.top),
      topupY: PLOT.bottom - (point.topups / maxTopups) * (PLOT.bottom - PLOT.top),
    };
  });

  const registrationsPath = chartPoints.map((point, index) => `${index === 0 ? "M" : "L"} ${point.x.toFixed(2)} ${point.registrationY.toFixed(2)}`).join(" ");
  const topupsPath = chartPoints.map((point, index) => `${index === 0 ? "M" : "L"} ${point.x.toFixed(2)} ${point.topupY.toFixed(2)}`).join(" ");
  const registrationArea = chartPoints.length > 0
    ? `${registrationsPath} L ${chartPoints.at(-1)!.x.toFixed(2)} ${PLOT.bottom} L ${chartPoints[0].x.toFixed(2)} ${PLOT.bottom} Z`
    : "";
  const topupArea = chartPoints.length > 0
    ? `${topupsPath} L ${chartPoints.at(-1)!.x.toFixed(2)} ${PLOT.bottom} L ${chartPoints[0].x.toFixed(2)} ${PLOT.bottom} Z`
    : "";
  const registrationTicks = Array.from({ length: GRID_STEPS + 1 }, (_, index) => (maxRegistrations * index) / GRID_STEPS);
  const topupTicks = Array.from({ length: GRID_STEPS + 1 }, (_, index) => (maxTopups * index) / GRID_STEPS);
  const tickIndexes = chartPoints.length <= 1
    ? [0]
    : Array.from({ length: 5 }, (_, index) => Math.round((index * (chartPoints.length - 1)) / 4));
  const activePoint = activeIndex === null ? null : chartPoints[clamp(activeIndex, 0, chartPoints.length - 1)] ?? null;
  const today = localDateValue(new Date());
  const tooltipLeft = activePoint ? `${clamp((activePoint.x / WIDTH) * 100, 16, 84)}%` : "50%";
  const tooltipTop = activePoint ? `${clamp((Math.min(activePoint.registrationY, activePoint.topupY) / HEIGHT) * 100, 24, 86)}%` : "24%";

  function handlePointerMove(event: PointerEvent<SVGSVGElement>) {
    if (chartPoints.length === 0 || event.pointerType === "touch") return;
    const bounds = event.currentTarget.getBoundingClientRect();
    if (bounds.width <= 0) return;
    const svgX = ((event.clientX - bounds.left) / bounds.width) * WIDTH;
    let nearestIndex = 0;
    let nearestDistance = Number.POSITIVE_INFINITY;
    chartPoints.forEach((point, index) => {
      const distance = Math.abs(point.x - svgX);
      if (distance < nearestDistance) {
        nearestDistance = distance;
        nearestIndex = index;
      }
    });
    setActiveIndex(nearestIndex);
  }

  function handleKeyDown(event: KeyboardEvent<SVGSVGElement>) {
    if (chartPoints.length === 0) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const current = activeIndex ?? (event.key === "ArrowRight" ? -1 : chartPoints.length);
      setActiveIndex(clamp(current + (event.key === "ArrowRight" ? 1 : -1), 0, chartPoints.length - 1));
    } else if (event.key === "Escape") {
      setActiveIndex(null);
    }
  }

  return (
    <Card className="space-y-4" aria-busy={loading}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h2 className="text-base font-semibold">{t.activity_heading}</h2>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className="h-0.5 w-4 rounded-full" style={{ backgroundColor: REGISTRATION_COLOR }} />
              {t.registrations_label}
            </span>
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className="h-0.5 w-4 rounded-full" style={{ backgroundColor: TOPUP_COLOR }} />
              {t.topups_label}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 sm:justify-end">
          {loading && <span className="text-xs text-muted-foreground" role="status">{t.loading_activity}</span>}
          <div className="inline-flex max-w-full flex-wrap rounded-lg border border-border bg-background/40 p-0.5" role="group" aria-label={t.activity_heading}>
            {RANGE_OPTIONS.map((option) => {
              const selected = range === option;
              return (
                <button
                  key={option}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => onRangeChange(option)}
                  className={buttonVariants({
                    variant: "ghost",
                    size: "xs",
                    className: `shrink-0 rounded-md px-2.5 py-1.5 text-xs active:translate-y-0 ${selected ? "bg-muted text-foreground" : "text-muted-foreground"}`,
                  })}
                >
                  {rangeLabel(option, t)}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {range === "custom" && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:max-w-xl">
          <label className="min-w-0">
            <span className="mb-1.5 block text-xs text-muted-foreground">{t.custom_start_label}</span>
            <input
              type="date"
              value={startDate}
              min={minDate}
              max={endDate || today}
              onChange={(event) => {
                const nextStart = event.target.value;
                onCustomRangeChange(nextStart, endDate && nextStart > endDate ? nextStart : endDate);
              }}
              className={dateInputClass}
            />
          </label>
          <label className="min-w-0">
            <span className="mb-1.5 block text-xs text-muted-foreground">{t.custom_end_label}</span>
            <input
              type="date"
              value={endDate}
              min={startDate || minDate}
              max={today}
              onChange={(event) => onCustomRangeChange(startDate, event.target.value)}
              className={dateInputClass}
            />
          </label>
        </div>
      )}

      <div className="relative min-w-0" aria-busy={loading}>
        {chartPoints.length === 0 ? (
          loading ? (
            <div className="flex h-[300px] items-end gap-2 overflow-hidden rounded-lg border border-border/60 bg-background/20 px-4 pb-10 pt-6 sm:h-[340px]" aria-hidden="true">
              <div className="h-[32%] flex-1 animate-pulse rounded-t bg-muted motion-reduce:animate-none" />
              <div className="h-[48%] flex-1 animate-pulse rounded-t bg-muted motion-reduce:animate-none" />
              <div className="h-[24%] flex-1 animate-pulse rounded-t bg-muted motion-reduce:animate-none" />
              <div className="h-[58%] flex-1 animate-pulse rounded-t bg-muted motion-reduce:animate-none" />
              <div className="h-[40%] flex-1 animate-pulse rounded-t bg-muted motion-reduce:animate-none" />
            </div>
          ) : (
            <div className="flex h-[300px] items-center justify-center rounded-lg border border-border/60 bg-background/20 px-6 text-center sm:h-[340px]">
              <p className="text-sm text-muted-foreground">{t.empty_activity}</p>
            </div>
          )
        ) : (
          <div className={`relative h-[300px] min-w-0 transition-opacity duration-300 motion-reduce:transition-none sm:h-[340px] ${loading ? "opacity-60" : "opacity-100"}`}>
            <svg
              viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
              preserveAspectRatio="none"
              role="img"
              aria-label={`${t.activity_heading}: ${t.registrations_label}, ${t.topups_label}`}
              tabIndex={0}
              onPointerMove={handlePointerMove}
              onPointerLeave={() => setActiveIndex(null)}
              onKeyDown={handleKeyDown}
              className="h-full w-full overflow-visible rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-accent-mid"
            >
              <title>{t.activity_heading}</title>
              <defs>
                <linearGradient id={`${id}-registrations`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" style={{ stopColor: REGISTRATION_COLOR }} stopOpacity="0.24" />
                  <stop offset="100%" style={{ stopColor: REGISTRATION_COLOR }} stopOpacity="0.015" />
                </linearGradient>
                <linearGradient id={`${id}-topups`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" style={{ stopColor: TOPUP_COLOR }} stopOpacity="0.2" />
                  <stop offset="100%" style={{ stopColor: TOPUP_COLOR }} stopOpacity="0.015" />
                </linearGradient>
              </defs>

              {registrationTicks.map((tick, index) => {
                const y = PLOT.bottom - (index / GRID_STEPS) * (PLOT.bottom - PLOT.top);
                const rubleTick = topupTicks[index];
                return (
                  <g key={`grid-${index}`}>
                    <line x1={PLOT.left} x2={PLOT.right} y1={y} y2={y} stroke={GRID_COLOR} strokeWidth="1" vectorEffect="non-scaling-stroke" />
                    <text x={PLOT.left - 10} y={y + 4} textAnchor="end" fill={MUTED_COLOR} fontSize="11">
                      {formatCount(tick, locale)}
                    </text>
                    <text x={PLOT.right + 12} y={y + 4} textAnchor="start" fill={MUTED_COLOR} fontSize="11">
                      {formatRubles(rubleTick, locale, true)}
                    </text>
                  </g>
                );
              })}

              {chartPoints.length > 1 && (
                <>
                  <path d={registrationArea} fill={`url(#${id}-registrations)`} className="transition-[d] duration-500 ease-out motion-reduce:transition-none" />
                  <path d={topupArea} fill={`url(#${id}-topups)`} className="transition-[d] duration-500 ease-out motion-reduce:transition-none" />
                </>
              )}
              <rect
                x={PLOT.left}
                y={PLOT.top}
                width={PLOT.right - PLOT.left}
                height={PLOT.bottom - PLOT.top}
                fill="transparent"
                pointerEvents="all"
              />
              <path
                d={registrationsPath}
                fill="none"
                stroke={REGISTRATION_COLOR}
                strokeWidth="2.5"
                strokeLinejoin="round"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
                className="transition-[d] duration-500 ease-out motion-reduce:transition-none"
              />
              <path
                d={topupsPath}
                fill="none"
                stroke={TOPUP_COLOR}
                strokeWidth="2.5"
                strokeLinejoin="round"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
                className="transition-[d] duration-500 ease-out motion-reduce:transition-none"
              />

              {tickIndexes.map((pointIndex, tickIndex) => {
                const point = chartPoints[pointIndex];
                if (!point) return null;
                const anchor = point.x <= PLOT.left + 8 ? "start" : point.x >= PLOT.right - 8 ? "end" : "middle";
                return (
                  <text
                    key={`date-${tickIndex}-${pointIndex}`}
                    x={point.x}
                    y={PLOT.bottom + 24}
                    textAnchor={anchor}
                    fill={MUTED_COLOR}
                    fontSize="11"
                    className={tickIndex % 2 === 1 ? "hidden sm:inline" : undefined}
                  >
                    {point.label}
                  </text>
                );
              })}

              {activePoint && (
                <g pointerEvents="none">
                  <line x1={activePoint.x} x2={activePoint.x} y1={PLOT.top} y2={PLOT.bottom} stroke={MUTED_COLOR} strokeWidth="1" vectorEffect="non-scaling-stroke" />
                  <circle cx={activePoint.x} cy={activePoint.registrationY} r="5" fill={REGISTRATION_COLOR} stroke="var(--color-background)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
                  <circle cx={activePoint.x} cy={activePoint.topupY} r="5" fill={TOPUP_COLOR} stroke="var(--color-background)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
                </g>
              )}
            </svg>

            {activePoint && (
              <div
                className="pointer-events-none absolute z-10 min-w-48 max-w-[calc(100%-1rem)] -translate-x-1/2 -translate-y-full rounded-lg border border-border bg-muted px-3 py-2 shadow-lg"
                style={{ left: `clamp(120px, ${tooltipLeft}, calc(100% - 120px))`, top: tooltipTop }}
                role="status"
                aria-live="polite"
              >
                <div className="mb-1 text-xs font-semibold text-foreground">{dateLabel(activePoint.timestamp, locale, hourly, longRange)}</div>
                <div className="flex items-center justify-between gap-4 text-xs">
                  <span className="inline-flex items-center gap-1.5 text-muted-foreground">
                    <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ backgroundColor: REGISTRATION_COLOR }} />
                    {t.registrations_label}
                  </span>
                  <span className="font-semibold tabular-nums">{formatCount(activePoint.registrations, locale)} {t.registrations_unit}</span>
                </div>
                <div className="flex items-center justify-between gap-4 text-xs">
                  <span className="inline-flex items-center gap-1.5 text-muted-foreground">
                    <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ backgroundColor: TOPUP_COLOR }} />
                    {t.topups_label}
                  </span>
                  <span className="font-semibold tabular-nums">{formatRubles(activePoint.topups, locale)}</span>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
