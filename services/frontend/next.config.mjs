import { configurationProblems } from "./scripts/env-config.mjs";

/** @type {import('next').NextConfig} */
const BASE_CONTENT_SECURITY_POLICY_DIRECTIVES = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' https://telegram.org https://challenges.cloudflare.com",
  "style-src 'self' 'unsafe-inline'",
  // Telegram profile photos (dashboard avatar) come from t.me, which redirects
  // to the telesco.pe CDN, so img-src must allow both hosts. See docs/api.md.
  "img-src 'self' data: blob: https://t.me https://*.telesco.pe",
  "font-src 'self'",
  "connect-src 'self' https://oauth.telegram.org https://challenges.cloudflare.com",
  "frame-src 'self' https://challenges.cloudflare.com",
  "form-action 'self'",
  "base-uri 'self'",
  "object-src 'none'",
];

const CONTENT_SECURITY_POLICY = [
  ...BASE_CONTENT_SECURITY_POLICY_DIRECTIVES,
  "frame-ancestors 'none'",
].join("; ");
const TELEGRAM_CONTENT_SECURITY_POLICY = [
  ...BASE_CONTENT_SECURITY_POLICY_DIRECTIVES,
  "frame-ancestors 'self' https://web.telegram.org",
].join("; ");
const DISABLE_CSP = process.env.DISABLE_CSP === "true";

const problems = configurationProblems(process.env, "build");
if (problems.length) {
  throw new Error(`Invalid build configuration: ${problems.join("; ")}`);
}

const COMMON_SECURITY_HEADERS = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-XSS-Protection", value: "1; mode=block" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];
const TELEGRAM_FRAME_HEADERS = [
  ...COMMON_SECURITY_HEADERS,
  ...(DISABLE_CSP ? [] : [{ key: "Content-Security-Policy", value: TELEGRAM_CONTENT_SECURITY_POLICY }]),
];
const DEFAULT_SECURITY_HEADERS = [
  ...(DISABLE_CSP ? [] : [{ key: "X-Frame-Options", value: "DENY" }]),
  ...COMMON_SECURITY_HEADERS,
  ...(DISABLE_CSP ? [] : [{ key: "Content-Security-Policy", value: CONTENT_SECURITY_POLICY }]),
];
// Every browser-facing page is part of the cabinet surface, including admin
// pages. APIs and static assets stay outside this rule and retain the default
// anti-embedding policy below. Keeping the page matcher broad means a newly
// added cabinet route cannot accidentally regress Telegram Web on Linux, Mac,
// Windows, or another browser client.
const HTML_PAGE_SOURCE = "/((?!api|_next|favicon\\.ico|.*\\..*).*)";
const STATIC_ASSET_CACHE_HEADERS = [
  // Public assets are not content-hashed, so keep the previous CDN lifetime
  // instead of Next's revalidate-on-every-load default.
  { key: "Cache-Control", value: "public, max-age=86400" },
];

const nextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // The backend dispatcher (src/lib/api/backend-dispatcher.ts) hands an undici
  // Agent to Node's built-in fetch; load undici from node_modules as-is rather
  // than bundling it into server chunks.
  serverExternalPackages: ["undici"],
  // Enables forbidden() + app/forbidden.tsx (403 boundary), mirroring the
  // built-in notFound()/not-found.tsx pair. See
  // docs/design-system/states-and-screens.md.
  experimental: {
    authInterrupts: true,
    // Next's built-in Proxy layer clones/buffers every request body — even
    // with no user middleware.ts — and silently truncates it past 10MB by
    // default. That was corrupting the multipart body of large Bedolaga
    // backup uploads before /api/cabinet/admin/migrations/bedolaga/upload's
    // route handler ever saw it, surfacing as a generic "invalid format"
    // error instead of the backend's real (properly translated)
    // file_too_large check. Some headroom above the backend's own
    // MIGRATION_UPLOAD_MAX_MB=100 absorbs multipart framing overhead so
    // that backend check — not this layer — is what actually rejects an
    // oversized file.
    proxyClientMaxBodySize: "110mb",
  },
  headers: async () => [
    {
      source: "/assets/:path*",
      headers: STATIC_ASSET_CACHE_HEADERS,
    },
    {
      // Telegram Web embeds every cabinet page in an iframe. Authorization
      // and admin permission checks remain server-side; this only controls
      // which parent origin may render the already-protected UI.
      source: HTML_PAGE_SOURCE,
      headers: TELEGRAM_FRAME_HEADERS,
    },
    {
      // JSON/API responses are not MiniApp documents and keep the default
      // anti-embedding policy. This also makes the page rule above explicit
      // rather than accidentally applying it to write-proxy endpoints.
      source: "/api/:path*",
      headers: DEFAULT_SECURITY_HEADERS,
    },
  ],
};

export default nextConfig;
