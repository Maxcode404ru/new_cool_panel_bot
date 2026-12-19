"use client";

import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { animate, type JSAnimation } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";
import { clearRestingStyles } from "@/components/ui/presence";
import { SWAP_TRANSITION } from "@/lib/motion";

const PANEL_VISIBLE = { opacity: 1, y: 0 };

/**
 * Locally switched settings section. Inactive slots use `display: none`, so
 * document height follows the active section; activation fades it in.
 */
export function PanelSlot({ active, children }: { active: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const animationRef = useRef<JSAnimation | null>(null);
  const wasActiveRef = useRef(active);

  useLayoutEffect(() => {
    const element = ref.current;
    const activated = active && !wasActiveRef.current;
    wasActiveRef.current = active;
    if (!element || !activated || prefersReducedMotion()) return;

    animationRef.current?.cancel();
    animationRef.current = animate(element, {
      opacity: [0, 1],
      y: [-4, 0],
      ...SWAP_TRANSITION,
      onComplete: () => clearRestingStyles(element, PANEL_VISIBLE),
    });
  }, [active]);

  useEffect(() => () => {
    animationRef.current?.cancel();
  }, []);

  return (
    <div ref={ref} aria-hidden={!active} className={active ? "relative" : "hidden"}>
      {children}
    </div>
  );
}
