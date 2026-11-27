"use client";

import { useEffect, useState } from "react";
import type { BrandingTheme } from "@/lib/branding-appearance";

export type ResolvedSiteTheme = "light" | "dark";

function resolveTheme(configured: BrandingTheme): ResolvedSiteTheme {
  if (configured === "light" || configured === "dark") return configured;
  if (typeof window === "undefined") return "dark";
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function resolveDocumentTheme(): ResolvedSiteTheme {
  if (typeof window === "undefined") return "dark";
  const configured = document.documentElement.dataset.theme;
  if (configured === "light" || configured === "dark") return configured;
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

/**
 * Canvas scenes cannot read CSS custom properties per frame, so they resolve
 * the same theme the document uses and react to OS changes in automatic mode.
 */
export function useResolvedSiteTheme(configured: BrandingTheme): ResolvedSiteTheme {
  const [theme, setTheme] = useState<ResolvedSiteTheme>(() => resolveTheme(configured));

  useEffect(() => {
    function update() {
      setTheme(resolveTheme(configured));
    }

    update();
    if (configured !== "auto") return;

    const query = window.matchMedia("(prefers-color-scheme: light)");
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, [configured]);

  return theme;
}

/**
 * For isolated canvas scenes that do not receive the configured theme as a
 * prop. It follows the document's `data-theme` attribute and OS changes.
 */
export function useDocumentSiteTheme(): ResolvedSiteTheme {
  const [theme, setTheme] = useState<ResolvedSiteTheme>(resolveDocumentTheme);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: light)");
    function update() {
      setTheme(resolveDocumentTheme());
    }

    update();
    media.addEventListener("change", update);
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      media.removeEventListener("change", update);
      observer.disconnect();
    };
  }, []);

  return theme;
}
