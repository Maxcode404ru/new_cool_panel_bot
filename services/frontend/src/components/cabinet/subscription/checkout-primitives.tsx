"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { animate, type JSAnimation } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";
import { cn } from "@/lib/utils";
import { formatCurrency } from "@/lib/format";
import { priceSpring } from "@/lib/motion";
import type { Locale } from "@/lib/i18n";

// Springs the text of a span toward `value`; under reduced motion it jumps.
// React renders only the first value, later frames are written to the DOM.
function AnimatedNumber({ value, format, className }: { value: number; format: (current: number) => string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [initialText] = useState(() => format(value));
  const stateRef = useRef({ current: value });
  const formatRef = useRef(format);
  const animationRef = useRef<JSAnimation | null>(null);

  useEffect(() => {
    formatRef.current = format;
    if (ref.current) ref.current.textContent = format(stateRef.current.current);
  }, [format]);

  useEffect(() => {
    const element = ref.current;
    const state = stateRef.current;
    if (!element || state.current === value) return;

    animationRef.current?.cancel();
    if (prefersReducedMotion()) {
      state.current = value;
      element.textContent = formatRef.current(value);
      return;
    }
    animationRef.current = animate(state, {
      current: value,
      ease: priceSpring(),
      onRender: () => {
        element.textContent = formatRef.current(state.current);
      },
    });
  }, [value]);

  useEffect(() => () => {
    animationRef.current?.cancel();
  }, []);

  // Tabular digits keep the width steady while the value counts.
  return <span ref={ref} className={cn("tabular-nums", className)}>{initialText}</span>;
}

export function AnimatedCurrency({
  value,
  lang,
  usdRubRate,
  className,
}: {
  value: number;
  lang: Locale;
  usdRubRate: string | null;
  className?: string;
}) {
  const format = useCallback((current: number) => formatCurrency(current, lang, usdRubRate), [lang, usdRubRate]);
  return <AnimatedNumber value={Number.isFinite(value) ? value : 0} format={format} className={className} />;
}

export function AnimatedInteger({ value, className }: { value: number; className?: string }) {
  return <AnimatedNumber value={value} format={formatInteger} className={className} />;
}

function formatInteger(current: number): string {
  return String(Math.round(current));
}

export function CheckoutSkeleton({ periodCount }: { periodCount: number }) {
  const rows = Math.max(1, Math.min(periodCount, 3));
  const pulse = "animate-pulse motion-reduce:animate-none rounded-lg bg-border/60";

  return (
    <div aria-busy="true" className="space-y-3">
      {periodCount > 1 && (
        <>
          <div className={`${pulse} h-3 w-14`} />
          <div className="space-y-2">
            {Array.from({ length: rows }, (_, index) => (
              <div key={index} className={`${pulse} h-12 w-full border border-border/60`} />
            ))}
          </div>
        </>
      )}
      <div className="flex items-center justify-between">
        <div className={`${pulse} h-3 w-32`} />
        <div className={`${pulse} h-8 w-24`} />
      </div>
      <div className={`${pulse} h-20 w-full border-t border-border/60`} />
      <div className={`${pulse} h-10 w-full`} />
    </div>
  );
}
