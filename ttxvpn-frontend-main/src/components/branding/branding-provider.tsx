"use client";

import { createContext, useContext, type ReactNode } from "react";

import { DEFAULT_BRANDING_NAME } from "@/lib/branding-appearance";

export interface BrandingValue {
  name: string;
  logoUrl: string | null;
}

const DEFAULT_BRANDING: BrandingValue = { name: DEFAULT_BRANDING_NAME, logoUrl: null };
const BrandingContext = createContext<BrandingValue>(DEFAULT_BRANDING);

export function BrandingProvider({ branding, children }: { branding: BrandingValue; children: ReactNode }) {
  return <BrandingContext.Provider value={branding}>{children}</BrandingContext.Provider>;
}

export function useBranding(): BrandingValue {
  return useContext(BrandingContext);
}
