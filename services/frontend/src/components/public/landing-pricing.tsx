"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, Globe2, Layers, MonitorSmartphone } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button-variants";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { formatBytes, formatDays } from "@/lib/format";
import {
  catalogPeriodDurations,
  formatPublicPrice,
  planLocationCount,
  type PlanPriceOption,
} from "@/lib/public-plans";
import {
  landingArrowState,
  landingCarouselEnabled,
  landingClickSuppressedAfterDrag,
  landingDragUpdate,
  landingHighlightedIndex,
  landingPlanKind,
  resolveLandingDuration,
  resolveLandingPlanDescription,
  selectLandingPlans,
  type LandingPlanKind,
} from "@/lib/landing-pricing";
import { landingPlanLoginHref } from "@/lib/subscription-selection";
import type { CabinetPlan } from "@/lib/api/plans";
import type { Locale } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export interface LandingPricingLabels {
  periodAria: string;
  plansAria: string;
  perPeriod: string;
  choosePlan: string;
  planIndex: string;
  prev: string;
  next: string;
  traffic: string;
  devices: string;
  locations: string;
  unlimited: string;
  discount: string;
  trial: string;
  daily: string;
  planTypes: Record<LandingPlanKind, string>;
  planDescriptions: Record<LandingPlanKind, string>;
}

interface LandingPricingProps {
  plans: CabinetPlan[];
  lang: Locale;
  labels: LandingPricingLabels;
}

function fillTemplate(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) => values[key] ?? match);
}

function PlanCard({
  plan,
  option,
  index,
  highlighted,
  lang,
  labels,
}: {
  plan: CabinetPlan;
  option: PlanPriceOption;
  index: number;
  highlighted: boolean;
  lang: Locale;
  labels: LandingPricingLabels;
}) {
  const kind = landingPlanKind(plan.plan_type);
  const name = plan.display_name?.trim() || plan.name;
  const locationCount = planLocationCount(plan);
  const discount = option.discountPercent ?? plan.discount_percent;
  const periodLabel = formatDays(option.durationDays, lang);
  const loginHref = landingPlanLoginHref(plan, option.periodId);
  const planLabel = fillTemplate(labels.planIndex, {
    index: String(index + 1).padStart(2, "0"),
    type: labels.planTypes[kind],
  });
  const description = resolveLandingPlanDescription(plan, kind, labels.planDescriptions);

  return (
    <article
      className={cn(
        "relative flex h-full flex-col rounded-xl border p-6",
        highlighted
          ? "border-accent-mid bg-muted/70"
          : "border-border bg-muted/40",
      )}
    >
      {highlighted && (
        <span aria-hidden="true" className="absolute left-5 right-5 top-0 h-0.5 rounded-full bg-accent-bright" />
      )}

      <div className="flex items-start justify-between gap-3">
        <h3 className="min-w-0 text-2xl font-extrabold tracking-[0.02em] sm:text-[1.75rem]">
          {name}
        </h3>
        <span className="shrink-0 pt-1 font-mono text-[10px] uppercase tracking-[0.1em] text-muted-foreground">
          {planLabel}
        </span>
      </div>

      <p className="mb-5 mt-2.5 text-sm leading-relaxed text-muted-foreground">
        {description}
      </p>

      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1.5">
        <p className="text-4xl font-extrabold leading-none tracking-[-0.045em] tabular-nums">
          {formatPublicPrice(option.price, lang)}
        </p>
        {(plan.plan_type === "trial" || plan.plan_type === "daily") && (
          <Badge variant="muted">
            {plan.plan_type === "trial" ? labels.trial : labels.daily}
          </Badge>
        )}
        {typeof discount === "number" && discount > 0 && (
          <Badge variant="accent">
            {fillTemplate(labels.discount, { percent: String(discount) })}
          </Badge>
        )}
      </div>
      <p className="mb-6 mt-2 text-xs text-muted-foreground">
        {fillTemplate(labels.perPeriod, { period: periodLabel })}
      </p>

      <dl className="mb-6 border-t border-border/70 text-sm">
        <div className="flex items-center justify-between gap-3 border-b border-border/60 py-3">
          <dt className="flex items-center gap-2 text-muted-foreground">
            <Layers size={16} strokeWidth={1.5} aria-hidden="true" />
            {labels.traffic}
          </dt>
          <dd className="text-right font-semibold tabular-nums">
            {plan.traffic_limit_bytes === null ? labels.unlimited : formatBytes(plan.traffic_limit_bytes)}
          </dd>
        </div>
        <div className="flex items-center justify-between gap-3 border-b border-border/60 py-3">
          <dt className="flex items-center gap-2 text-muted-foreground">
            <MonitorSmartphone size={16} strokeWidth={1.5} aria-hidden="true" />
            {labels.devices}
          </dt>
          <dd className="text-right font-semibold tabular-nums">{plan.device_limit}</dd>
        </div>
        <div className="flex items-center justify-between gap-3 border-b border-border/60 py-3">
          <dt className="flex items-center gap-2 text-muted-foreground">
            <Globe2 size={16} strokeWidth={1.5} aria-hidden="true" />
            {labels.locations}
          </dt>
          <dd className="text-right font-semibold tabular-nums">
            {locationCount > 0 ? locationCount : "—"}
          </dd>
        </div>
      </dl>

      {loginHref && (
        <Link
          href={loginHref}
          className={buttonVariants({
            variant: highlighted ? "primary" : "secondary",
            size: "md",
            className: "mt-auto w-full",
          })}
        >
          {fillTemplate(labels.choosePlan, { plan: name })}
        </Link>
      )}
    </article>
  );
}

export function LandingPricing({ plans, lang, labels }: LandingPricingProps) {
  const durations = useMemo(() => catalogPeriodDurations(plans), [plans]);
  const [selectedDuration, setSelectedDuration] = useState<number | null>(null);
  const activeDuration = useMemo(
    () => resolveLandingDuration(plans, selectedDuration),
    [plans, selectedDuration],
  );
  const visiblePlans = useMemo<Array<{ plan: CabinetPlan; option: PlanPriceOption }>>(
    () => selectLandingPlans(plans, activeDuration),
    [activeDuration, plans],
  );

  const isCarousel = landingCarouselEnabled(visiblePlans.length);
  const highlightedIndex = landingHighlightedIndex(visiblePlans.length);
  const scrollerRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{ pointerId: number; startX: number; startLeft: number; moved: boolean } | null>(null);
  const suppressClickRef = useRef(false);
  const [dragging, setDragging] = useState(false);
  const [canScroll, setCanScroll] = useState({ prev: false, next: false });
  const reducedMotion = useReducedMotion();

  const updateScrollState = useCallback(() => {
    const scroller = scrollerRef.current;
    if (!scroller) {
      setCanScroll({ prev: false, next: false });
      return;
    }
    setCanScroll(landingArrowState(scroller.scrollLeft, scroller.clientWidth, scroller.scrollWidth));
  }, []);

  useEffect(() => {
    const scroller = scrollerRef.current;
    if (scroller) scroller.scrollLeft = 0;
    updateScrollState();
    if (!scroller || !isCarousel) return;
    scroller.addEventListener("scroll", updateScrollState, { passive: true });
    window.addEventListener("resize", updateScrollState);
    return () => {
      scroller.removeEventListener("scroll", updateScrollState);
      window.removeEventListener("resize", updateScrollState);
    };
  }, [activeDuration, isCarousel, updateScrollState, visiblePlans.length]);

  function scrollByPage(direction: -1 | 1) {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    scroller.scrollBy({
      left: direction * scroller.clientWidth,
      behavior: reducedMotion ? "auto" : "smooth",
    });
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (!isCarousel || event.pointerType !== "mouse" || event.button !== 0) return;
    const scroller = scrollerRef.current;
    if (!scroller) return;
    const target = event.target as HTMLElement | null;
    if (target?.closest("a,button")) return;
    event.preventDefault();
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startLeft: scroller.scrollLeft,
      moved: false,
    };
    scroller.setPointerCapture(event.pointerId);
    setDragging(true);
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    const scroller = scrollerRef.current;
    if (!drag || !scroller || drag.pointerId !== event.pointerId) return;
    const update = landingDragUpdate({
      startLeft: drag.startLeft,
      startX: drag.startX,
      clientX: event.clientX,
      alreadyMoved: drag.moved,
    });
    drag.moved = update.moved;
    if (drag.moved) {
      event.preventDefault();
      scroller.scrollLeft = update.scrollLeft;
    }
  }

  function finishDrag(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    const scroller = scrollerRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    if (scroller?.hasPointerCapture(event.pointerId)) {
      scroller.releasePointerCapture(event.pointerId);
    }
    if (landingClickSuppressedAfterDrag(drag.moved)) {
      suppressClickRef.current = true;
      window.setTimeout(() => {
        suppressClickRef.current = false;
      }, 0);
    }
    dragRef.current = null;
    setDragging(false);
  }

  function handleClickCapture(event: ReactMouseEvent<HTMLDivElement>) {
    if (!suppressClickRef.current) return;
    event.preventDefault();
    event.stopPropagation();
  }

  const scrollerStyle: CSSProperties | undefined = isCarousel
    ? { scrollBehavior: dragging || reducedMotion ? "auto" : "smooth" }
    : undefined;

  return (
    <div className="mt-8">
      {durations.length > 1 && (
        <div
          className="mx-auto mb-7 flex w-max max-w-full gap-1 overflow-x-auto rounded-lg border border-border bg-muted/40 p-1 scrollbar-hidden"
          role="group"
          aria-label={labels.periodAria}
        >
          {durations.map((duration) => {
            const active = duration === activeDuration;
            return (
              <button
                key={duration}
                type="button"
                aria-pressed={active}
                onClick={() => setSelectedDuration(duration)}
                className={cn(
                  "shrink-0 whitespace-nowrap rounded-md border px-4 py-2 text-sm font-semibold transition-colors duration-150 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background",
                  active
                    ? "border-accent-mid bg-accent/20 text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {formatDays(duration, lang)}
              </button>
            );
          })}
        </div>
      )}

      <div
        className={cn(
          "relative",
          isCarousel && "lg:px-12",
        )}
      >
        {isCarousel && (
          <>
            <button
              type="button"
              onClick={() => scrollByPage(-1)}
              disabled={!canScroll.prev}
              aria-label={labels.prev}
              title={labels.prev}
              className="absolute left-0 top-1/2 z-10 hidden h-10 w-10 -translate-y-1/2 items-center justify-center rounded-lg border border-border bg-background/95 text-foreground shadow-sm backdrop-blur transition-colors duration-150 hover:bg-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-35 lg:inline-flex"
            >
              <ChevronLeft size={18} strokeWidth={1.6} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => scrollByPage(1)}
              disabled={!canScroll.next}
              aria-label={labels.next}
              title={labels.next}
              className="absolute right-0 top-1/2 z-10 hidden h-10 w-10 -translate-y-1/2 items-center justify-center rounded-lg border border-border bg-background/95 text-foreground shadow-sm backdrop-blur transition-colors duration-150 hover:bg-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-35 lg:inline-flex"
            >
              <ChevronRight size={18} strokeWidth={1.6} aria-hidden="true" />
            </button>
          </>
        )}

        {isCarousel ? (
          <div
            ref={scrollerRef}
            role="group"
            aria-label={labels.plansAria}
            className={cn(
              "scrollbar-hidden flex snap-x snap-mandatory gap-4 overflow-x-auto pb-1 select-none",
              dragging ? "cursor-grabbing" : "cursor-grab",
            )}
            style={scrollerStyle}
            onScroll={updateScrollState}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={finishDrag}
            onPointerCancel={finishDrag}
            onLostPointerCapture={finishDrag}
            onDragStart={(event) => event.preventDefault()}
            onClickCapture={handleClickCapture}
          >
            {visiblePlans.map(({ plan, option }, index) => (
              <div
                key={plan.id}
                className="w-full shrink-0 snap-start sm:w-[calc((100%-1rem)/2)] lg:w-[calc((100%-2rem)/3)]"
              >
                <PlanCard
                  plan={plan}
                  option={option}
                  index={index}
                  highlighted={index === highlightedIndex}
                  lang={lang}
                  labels={labels}
                />
              </div>
            ))}
          </div>
        ) : (
          <div
            className={cn(
              "grid grid-cols-1 gap-4",
              visiblePlans.length === 1 && "mx-auto max-w-md",
              visiblePlans.length === 2 && "mx-auto max-w-3xl sm:grid-cols-2",
              visiblePlans.length === 3 && "sm:grid-cols-2 lg:grid-cols-3",
            )}
          >
            {visiblePlans.map(({ plan, option }, index) => (
              <PlanCard
                key={plan.id}
                plan={plan}
                option={option}
                index={index}
                highlighted={index === highlightedIndex}
                lang={lang}
                labels={labels}
              />
            ))}
          </div>
        )}

        {isCarousel && (
          <div className="mt-4 flex justify-center gap-3 lg:hidden">
            <button
              type="button"
              onClick={() => scrollByPage(-1)}
              disabled={!canScroll.prev}
              aria-label={labels.prev}
              title={labels.prev}
              className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-background/95 text-foreground shadow-sm transition-colors duration-150 hover:bg-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-35"
            >
              <ChevronLeft size={18} strokeWidth={1.6} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => scrollByPage(1)}
              disabled={!canScroll.next}
              aria-label={labels.next}
              title={labels.next}
              className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-background/95 text-foreground shadow-sm transition-colors duration-150 hover:bg-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-35"
            >
              <ChevronRight size={18} strokeWidth={1.6} aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
