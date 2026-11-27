"use client";

import { useEffect, useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { animate, type JSAnimation } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";
import { clearRestingStyles } from "@/components/ui/presence";
import { FADE_UP, FADE_UP_REVEAL_FALLBACK_MS } from "@/lib/motion";

type FadeInTag = "div" | "h1" | "p";

/** Hidden by `[data-motion-enter]` in globals.css until the animation begins, also in server HTML. */
export const FADE_UP_ATTRIBUTE = { "data-motion-enter": "fade-up" } as const;

/** `fadeUp` entry; `delay` is in seconds. Reduced motion keeps the fade only. */
export function useFadeUp(ref: RefObject<HTMLElement | null>, delay = 0) {
  const animationRef = useRef<JSAnimation | null>(null);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const reduced = prefersReducedMotion();
    const to = { opacity: 1, y: 0 };

    animationRef.current?.cancel();
    // Reveal insurance: the healthy path clears this in `onBegin` within one
    // frame; only a never-starting animation lets it uncover the content.
    const revealTimer = window.setTimeout(
      () => element.removeAttribute("data-motion-enter"),
      FADE_UP_REVEAL_FALLBACK_MS,
    );
    try {
      animationRef.current = animate(element, {
        opacity: [0, 1],
        y: reduced ? 0 : [FADE_UP.distance, 0],
        duration: FADE_UP.duration,
        delay: delay * 1000,
        ease: FADE_UP.ease,
        onBegin: () => {
          window.clearTimeout(revealTimer);
          element.removeAttribute("data-motion-enter");
        },
        onComplete: () => clearRestingStyles(element, to),
      });
    } catch {
      window.clearTimeout(revealTimer);
      element.removeAttribute("data-motion-enter");
    }
    return () => window.clearTimeout(revealTimer);
  }, [delay, ref]);

  useEffect(() => () => {
    animationRef.current?.cancel();
  }, []);
}

interface FadeInProps {
  as?: FadeInTag;
  children: ReactNode;
  className?: string;
  custom?: number;
}

export function FadeIn({ as = "div", children, className, custom = 0 }: FadeInProps) {
  const ref = useRef<HTMLDivElement>(null);
  const Component = as as "div";
  useFadeUp(ref, custom);

  return (
    <Component ref={ref} className={className} {...FADE_UP_ATTRIBUTE}>
      {children}
    </Component>
  );
}
