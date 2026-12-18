"use client";

import { useEffect, useRef, useState, type Ref } from "react";
import { marqueeNeedsScroll } from "@/lib/landing-marquee";
import type { PlanLocationEntry } from "@/lib/public-plans";

interface LandingMarqueeProps {
  locations: PlanLocationEntry[];
  ariaLabel: string;
}

function renderLocation(location: PlanLocationEntry, key: string) {
  return (
    <span key={key} className="inline-flex items-center gap-2 whitespace-nowrap">
      <span className="inline-flex items-center gap-2 whitespace-nowrap text-sm font-bold">
        {location.countryCode && (
          <img
            src={`/api/flags/${encodeURIComponent(location.countryCode)}.svg`}
            alt=""
            width={22}
            height={22}
            className="h-[22px] w-[22px] shrink-0 rounded-sm object-contain"
            loading="lazy"
          />
        )}
        {location.name}
      </span>
      <span className="text-xl font-normal text-accent-bright" aria-hidden="true">
        /
      </span>
    </span>
  );
}

function LocationGroup({
  locations,
  prefix,
  groupRef,
  className = "",
}: {
  locations: PlanLocationEntry[];
  prefix: string;
  groupRef?: Ref<HTMLDivElement>;
  className?: string;
}) {
  return (
    <div
      ref={groupRef}
      className={`landing-marquee-group flex shrink-0 flex-nowrap items-center gap-x-4 ${className}`.trim()}
    >
      {locations.map((location, index) =>
        renderLocation(location, `${prefix}-${location.name}-${index}`)
      )}
    </div>
  );
}

function visibleListWidth(element: HTMLElement): number {
  const style = window.getComputedStyle(element);
  const padding = (Number.parseFloat(style.paddingLeft) || 0) + (Number.parseFloat(style.paddingRight) || 0);
  return Math.max(0, element.getBoundingClientRect().width - padding);
}

function LandingMarqueeRow({ locations, ariaLabel }: LandingMarqueeProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const [overflowing, setOverflowing] = useState(false);

  useEffect(() => {
    const container = containerRef.current;
    const list = listRef.current;
    if (!container || !list) return;

    const update = () => {
      setOverflowing(marqueeNeedsScroll(visibleListWidth(list), container.clientWidth));
    };

    update();
    const observer = typeof ResizeObserver === "undefined"
      ? null
      : new ResizeObserver(update);
    observer?.observe(container);
    observer?.observe(list);
    window.addEventListener("resize", update);

    let cancelled = false;
    if (typeof document !== "undefined" && document.fonts?.ready) {
      void document.fonts.ready
        .then(() => {
          if (!cancelled) update();
        })
        .catch(() => {});
    }

    return () => {
      cancelled = true;
      observer?.disconnect();
      window.removeEventListener("resize", update);
    };
  }, [locations]);

  return (
    <div
      ref={containerRef}
      className={`landing-marquee w-full ${overflowing ? "landing-marquee-active" : ""}`.trim()}
      role="group"
      aria-label={ariaLabel}
      tabIndex={overflowing ? 0 : undefined}
    >
      <ul className="sr-only">
        {locations.map((location, index) => (
          <li key={`${location.name}-${index}`}>{location.name}</li>
        ))}
      </ul>
      <div className="landing-marquee-track" aria-hidden="true">
        <LocationGroup locations={locations} prefix="base" groupRef={listRef} />
        {overflowing && (
          <LocationGroup
            locations={locations}
            prefix="duplicate"
            className="landing-marquee-duplicate"
          />
        )}
      </div>
    </div>
  );
}

export function LandingMarquee({ locations, ariaLabel }: LandingMarqueeProps) {
  if (locations.length === 0) return null;
  return <LandingMarqueeRow locations={locations} ariaLabel={ariaLabel} />;
}
