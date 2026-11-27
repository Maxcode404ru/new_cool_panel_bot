"use client";

import { useEffect, useRef } from "react";
import { animate, cubicBezier, type JSAnimation } from "animejs";
import { prefersReducedMotion } from "@/hooks/use-reduced-motion";

// Opacity only: scaling the large 1px rings made their edges shimmer.
const RINGS = [
  { className: "border-accent-bright/[0.07] w-[340px] h-[340px]", duration: 9000, offset: 0 },
  { className: "border-accent-mid/[0.14] w-[560px] h-[560px]", duration: 13000, offset: 3000 },
  { className: "border-accent-bright/[0.05] w-[800px] h-[800px]", duration: 17000, offset: 7000 },
] as const;

const BREATHE_EASE = cubicBezier(0.42, 0, 0.58, 1);

export function WipSignalRings() {
  const ringRefs = useRef<(HTMLSpanElement | null)[]>([]);

  useEffect(() => {
    if (prefersReducedMotion()) return;
    const animations: JSAnimation[] = [];
    RINGS.forEach((ring, index) => {
      const element = ringRefs.current[index];
      if (!element) return;
      const animation = animate(element, {
        opacity: [0.6, 1, 0.6],
        duration: ring.duration,
        ease: BREATHE_EASE,
        loop: true,
      });
      animation.seek(ring.offset);
      animations.push(animation);
    });
    return () => animations.forEach((animation) => animation.revert());
  }, []);

  return (
    <div
      aria-hidden
      className="absolute inset-0 flex items-center justify-center pointer-events-none [mask-image:radial-gradient(circle,black_0%,black_45%,transparent_75%)]"
    >
      {RINGS.map((ring, index) => (
        <span
          key={ring.duration}
          ref={(element) => {
            ringRefs.current[index] = element;
          }}
          className={`absolute rounded-full border ${ring.className}`}
        />
      ))}
    </div>
  );
}
