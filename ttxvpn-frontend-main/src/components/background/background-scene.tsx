"use client";

import { Starfield } from "@/components/background/starfield";
import { Constellation } from "@/components/background/constellation";
import { useResolvedSiteTheme } from "@/hooks/use-site-theme";
import type { BrandingBackground, BrandingTheme } from "@/lib/branding-appearance";

interface BackgroundSceneProps {
  mode: BrandingBackground;
  theme: BrandingTheme;
}

/** The single root-level decorative background for every page. */
export function BackgroundScene({ mode, theme }: BackgroundSceneProps) {
  const resolvedTheme = useResolvedSiteTheme(theme);
  if (mode === "off") return null;
  return mode === "constellation"
    ? <Constellation theme={resolvedTheme} />
    : <Starfield theme={resolvedTheme} />;
}
