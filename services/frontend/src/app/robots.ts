import type { MetadataRoute } from "next";
import { getSiteUrl } from "@/lib/site-url";

export default function robots(): MetadataRoute.Robots {
  const base = getSiteUrl();
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        disallow: [
          "/api/cabinet/",
          "/api/auth/",
          "/api/security/",
          "/api/health/",
          "/admin/",
          "/dashboard",
          "/subscription",
          "/balance",
          "/referrals",
          "/profile",
          "/support",
          "/faq",
          "/news",
          "/pay/",
          "/turnstile",
          "/r/",
          "/c/",
        ],
      },
    ],
    sitemap: `${base}/sitemap.xml`,
  };
}
