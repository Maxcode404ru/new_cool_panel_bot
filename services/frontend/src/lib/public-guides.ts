export const PUBLIC_GUIDE_SLUGS = ["iphone", "android", "windows", "macos", "telegram"] as const;

export type PublicGuideSlug = (typeof PUBLIC_GUIDE_SLUGS)[number];

export function isPublicGuideSlug(value: string): value is PublicGuideSlug {
  return (PUBLIC_GUIDE_SLUGS as readonly string[]).includes(value);
}
