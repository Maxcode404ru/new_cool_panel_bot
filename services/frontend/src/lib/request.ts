export function getPublicOrigin(request: Request): string {
  const configuredOrigin = process.env.NEXT_PUBLIC_SITE_URL;
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  const proto = request.headers.get("x-forwarded-proto") ?? "https";

  if (configuredOrigin) {
    const expectedHost = new URL(configuredOrigin).host;
    if (host !== expectedHost) {
      return configuredOrigin;
    }
    return `${proto}://${host}`;
  }

  if (!host) {
    throw new Error("Unable to determine request host: no Host header");
  }
  return `${proto}://${host}`;
}

/**
 * Determine whether the browser-facing request is HTTPS after the reverse
 * proxy has been accounted for. This must use request metadata rather than
 * NODE_ENV: staging/dev deployments are production Next.js builds too, and
 * Telegram Mini Apps need Secure + SameSite=None + Partitioned cookies on
 * both public hosts.
 */
export function isSecureRequest(request: Request): boolean {
  const forwardedProto = request.headers.get("x-forwarded-proto")?.split(",", 1)[0]?.trim().toLowerCase();
  if (forwardedProto) {
    return forwardedProto === "https";
  }

  try {
    if (new URL(request.url).protocol === "https:") {
      return true;
    }
  } catch {
    // A malformed/internal test URL falls through to the configured origin.
  }

  const configuredOrigin = process.env.NEXT_PUBLIC_SITE_URL;
  if (!configuredOrigin) {
    return false;
  }

  try {
    return new URL(configuredOrigin).protocol === "https:";
  } catch {
    return false;
  }
}
