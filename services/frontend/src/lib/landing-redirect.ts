/** Authenticated visitors see the cabinet: the public landing is only for anonymous sessions. */
export function authenticatedLandingRedirect(pathname: string, hasSession: boolean): string | null {
  return pathname === "/" && hasSession ? "/dashboard" : null;
}
