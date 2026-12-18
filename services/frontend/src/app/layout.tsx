import type { Metadata } from "next";
import type { CSSProperties } from "react";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { getSiteUrl } from "@/lib/site-url";
import { BackgroundScene } from "@/components/background/background-scene";
import { RouteProgress } from "@/components/cabinet/route-progress";
import { BrandingProvider } from "@/components/branding/branding-provider";
import { fetchPublicBranding, type PublicBranding } from "@/lib/api/branding";
import { brandingTokenStyle } from "@/lib/branding-appearance";
import { SITE_FONT_FALLBACK_FAMILY, SITE_FONT_FAMILY } from "@/lib/branding-fonts";
import { ASSETS } from "@/lib/assets";
import "./globals.css";

const FONT_ASSETS = {
  "geist-sans": ASSETS.fontGeistSans,
  "geist-mono": ASSETS.fontGeistMono,
  "geist-serif": ASSETS.fontGeistSerif,
  "geist-pixel": ASSETS.fontGeistPixel,
} as const;

function brandingFontUrl(branding: PublicBranding): string {
  if (branding.font === "custom" && branding.custom_font_url) return branding.custom_font_url;
  if (branding.font === "custom") return ASSETS.fontGeistSans;
  return FONT_ASSETS[branding.font];
}

function fontFaceCss(url: string): string {
  return `@font-face {
  font-family: ${SITE_FONT_FAMILY};
  src: url("${url}") format("woff2");
  font-weight: 100 900;
  font-style: normal;
  font-display: swap;
}
@font-face {
  font-family: ${SITE_FONT_FALLBACK_FAMILY};
  src: url("${ASSETS.fontGeistSans}") format("woff2");
  font-weight: 100 900;
  font-style: normal;
  font-display: swap;
}`;
}

export async function generateMetadata(): Promise<Metadata> {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const branding = await fetchPublicBranding();
  const siteUrl = getSiteUrl();
  const defaultTitle = branding.name;
  const images = branding.logo_url ? [{ url: branding.logo_url, alt: branding.name }] : undefined;
  return {
    metadataBase: new URL(siteUrl),
    applicationName: branding.name,
    title: {
      default: defaultTitle,
      template: `%s — ${branding.name}`,
    },
    description: t.meta.description,
    robots: { index: true, follow: true },
    icons: { icon: branding.logo_url ?? "/api/branding/favicon" },
    openGraph: {
      title: defaultTitle,
      description: t.meta.description,
      url: siteUrl,
      siteName: branding.name,
      locale: lang === "ru" ? "ru_RU" : "en_US",
      type: "website",
      images,
    },
    twitter: {
      card: images ? "summary_large_image" : "summary",
      title: defaultTitle,
      description: t.meta.description,
      images,
    },
  };
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const lang = await getRequestLocale();
  const branding = await fetchPublicBranding();
  const fontUrl = brandingFontUrl(branding);

  return (
    <html
      lang={lang}
      suppressHydrationWarning
      data-scroll-behavior="smooth"
      data-theme={branding.theme}
      style={brandingTokenStyle(branding) as CSSProperties}
    >
      <head>
        <style>{fontFaceCss(fontUrl)}</style>
        <link
          rel="preload"
          as="font"
          type="font/woff2"
          href={fontUrl}
          crossOrigin="anonymous"
        />
      </head>
      <body className="flex flex-col min-h-screen">
        <BackgroundScene mode={branding.background} theme={branding.theme} />
        <RouteProgress />
        <BrandingProvider branding={{ name: branding.name, logoUrl: branding.logo_url }}>
          {children}
        </BrandingProvider>
      </body>
    </html>
  );
}
