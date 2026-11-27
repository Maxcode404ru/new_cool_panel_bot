"use client";

import { useLayoutEffect, useRef, type CSSProperties } from "react";
import { animate, type JSAnimation } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";
import { SELECTION_TRANSITION } from "@/lib/motion";

const INSET_PROPERTIES = ["left", "top", "right", "bottom"] as const;
const HANDOFF_WINDOW_MS = 100;

const lastRects = new Map<string, { rect: DOMRect; time: number }>();

interface SharedHighlightProps {
  /** Highlights of one group hand their position to each other. */
  group: string;
  className?: string;
  style?: CSSProperties;
}

/**
 * Selection highlight rendered only inside the active item. When the active
 * item changes, the new highlight starts at the rectangle of the one that was
 * removed in the same commit and springs its insets to its own position, so
 * border radius and inset borders are never scaled.
 */
export function SharedHighlight({ group, className, style }: SharedHighlightProps) {
  const ref = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;

    const previous = lastRects.get(group);
    lastRects.delete(group);
    let animation: JSAnimation | null = null;

    if (previous && performance.now() - previous.time < HANDOFF_WINDOW_MS && !prefersReducedMotion()) {
      const rect = element.getBoundingClientRect();
      const computed = getComputedStyle(element);
      const resting = {
        left: parseFloat(computed.left) || 0,
        top: parseFloat(computed.top) || 0,
        right: parseFloat(computed.right) || 0,
        bottom: parseFloat(computed.bottom) || 0,
      };
      animation = animate(element, {
        left: [resting.left + previous.rect.left - rect.left, resting.left],
        top: [resting.top + previous.rect.top - rect.top, resting.top],
        right: [resting.right + rect.right - previous.rect.right, resting.right],
        bottom: [resting.bottom + rect.bottom - previous.rect.bottom, resting.bottom],
        ...SELECTION_TRANSITION(),
        onComplete: () => INSET_PROPERTIES.forEach((property) => element.style.removeProperty(property)),
      });
    }

    return () => {
      lastRects.set(group, { rect: element.getBoundingClientRect(), time: performance.now() });
      animation?.cancel();
    };
  }, [group]);

  return <span ref={ref} aria-hidden="true" className={className} style={style} />;
}
