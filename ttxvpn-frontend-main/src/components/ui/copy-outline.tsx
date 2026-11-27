"use client";

import { useLayoutEffect, useRef } from "react";
import { animate } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";
import { COPY_FEEDBACK_MS } from "@/hooks/use-copy-feedback";

/**
 * Green copy confirmation ring for a `.copy-outline` button: the outline
 * recedes from the top toward the bottom for `COPY_FEEDBACK_MS`. Under reduced
 * motion it stays whole until the confirmation ends.
 */
export function CopyOutline() {
  const ref = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || prefersReducedMotion()) return;
    const animation = animate(element, {
      "--copy-outline-recede": ["0deg", "180deg"],
      duration: COPY_FEEDBACK_MS,
      ease: "linear",
    });
    return () => {
      animation.cancel();
    };
  }, []);

  return <span ref={ref} aria-hidden="true" className="copy-outline-ring" />;
}
