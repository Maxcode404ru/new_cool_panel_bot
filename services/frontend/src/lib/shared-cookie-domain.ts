"use client";

const TWENTUR_APEX_DOMAIN = "twentur.com";

export function sharedCookieDomain(): string | undefined {
  if (typeof location === "undefined") return undefined;
  const host = location.hostname;
  return host === TWENTUR_APEX_DOMAIN || host.endsWith(`.${TWENTUR_APEX_DOMAIN}`)
    ? TWENTUR_APEX_DOMAIN
    : undefined;
}
