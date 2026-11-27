"use client";

import { Suspense, useRef, type ReactNode } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { FADE_UP_ATTRIBUTE, useFadeUp } from "@/components/ui/fade-in";

function PageFadeInFrame({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useFadeUp(ref);

  return <div ref={ref} {...FADE_UP_ATTRIBUTE}>{children}</div>;
}

function PageFadeInContent({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const routeKey = `${pathname}?${searchParams.toString()}`;

  return <PageFadeInFrame key={routeKey}>{children}</PageFadeInFrame>;
}

export function PageFadeIn({ children }: { children: ReactNode }) {
  return <Suspense fallback={children}><PageFadeInContent>{children}</PageFadeInContent></Suspense>;
}
