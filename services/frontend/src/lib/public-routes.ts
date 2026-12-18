/**
 * Public pages that are intended for search indexes. The root route is exact;
 * nested routes below each prefix are included.
 */
export const PUBLIC_SEO_PATHS = [
  "/",
  "/pricing",
  "/features",
  "/locations",
  "/how-to-connect",
  "/guides",
  "/documents",
  "/terms",
  "/privacy",
  "/information",
  "/about",
  "/contacts",
] as const;

export function isPublicSeoPath(pathname: string): boolean {
  return PUBLIC_SEO_PATHS.some((path) =>
    path === "/" ? pathname === "/" : pathname === path || pathname.startsWith(`${path}/`)
  );
}
