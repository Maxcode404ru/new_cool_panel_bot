import "server-only";
import { createHash, createHmac, timingSafeEqual } from "node:crypto";
import { sanitizeNextPath } from "./navigation.ts";

export const OAUTH_STATE_TTL_SECONDS = 600;
export const MAX_BROWSER_OAUTH_FLOWS = 5;
export type OAuthMode = "login" | "link";

interface BrowserFlow {
  stateHash: string;
  provider: string;
  mode: OAuthMode;
  expiresAt: number;
  returnPath?: string;
}

function hashState(state: string): string {
  return createHash("sha256").update(state).digest("base64url");
}

function cookiePrefix(): string {
  return process.env.NODE_ENV === "production" ? "__Host-ttx_oauth_" : "ttx_oauth_";
}

export function oauthCookieName(state: string): string {
  return cookiePrefix() + hashState(state);
}

function signature(payload: string): Buffer {
  const secret = process.env.JWT_SECRET;
  if (!secret) throw new Error("JWT_SECRET is not configured");
  return createHmac("sha256", secret).update("oauth-browser-binding:v1:" + payload).digest();
}

function readFlow(value: string | undefined, now: number): BrowserFlow | null {
  try {
    if (!value || value.length > 1024) return null;
    const parts = value.split(".");
    if (parts.length !== 2) return null;
    const expected = signature(parts[0]);
    const actual = Buffer.from(parts[1], "base64url");
    if (actual.length !== expected.length || !timingSafeEqual(actual, expected)) return null;
    const flow = JSON.parse(Buffer.from(parts[0], "base64url").toString("utf8"));
    if (
      typeof flow.stateHash !== "string" || !/^[\w-]{43}$/.test(flow.stateHash) ||
      typeof flow.provider !== "string" ||
      (flow.mode !== "login" && flow.mode !== "link") ||
      !Number.isSafeInteger(flow.expiresAt) || flow.expiresAt <= now ||
      flow.expiresAt > now + OAUTH_STATE_TTL_SECONDS
    ) return null;
    if (flow.returnPath !== undefined && (
      typeof flow.returnPath !== "string" ||
      flow.returnPath.length > 512 ||
      sanitizeNextPath(flow.returnPath) !== flow.returnPath
    )) return null;
    return flow;
  } catch {
    return null;
  }
}

export function hasOAuthFlowCapacity(
  cookies: { name: string; value: string }[], now = Math.floor(Date.now() / 1000),
): boolean {
  return cookies.filter((cookie) => cookie.name.startsWith(cookiePrefix()) && readFlow(cookie.value, now)).length < MAX_BROWSER_OAUTH_FLOWS;
}

export function createOAuthBinding(
  authorizationUrl: string, provider: string, mode: OAuthMode,
  startedAt = Math.floor(Date.now() / 1000), now = Math.floor(Date.now() / 1000),
  returnPath?: string | null,
) {
  const states = new URL(authorizationUrl).searchParams.getAll("state");
  if (states.length !== 1 || !states[0]) throw new Error("Invalid authorization URL");
  const expiresAt = startedAt + OAUTH_STATE_TTL_SECONDS;
  if (expiresAt <= now) throw new Error("Authorization flow expired");
  const normalizedReturnPath = mode === "login" && returnPath
    ? sanitizeNextPath(returnPath)
    : null;
  const storedReturnPath = normalizedReturnPath && normalizedReturnPath !== "/dashboard"
    ? normalizedReturnPath
    : undefined;
  const flow: BrowserFlow = {
    stateHash: hashState(states[0]),
    provider,
    mode,
    expiresAt,
    ...(storedReturnPath ? { returnPath: storedReturnPath } : {}),
  };
  const payload = Buffer.from(JSON.stringify(flow)).toString("base64url");
  return {
    name: oauthCookieName(states[0]),
    value: payload + "." + signature(payload).toString("base64url"),
    options: {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax" as const,
      path: "/",
      maxAge: expiresAt - now,
    },
  };
}

export function verifyOAuthBinding(
  value: string | undefined, state: string, provider: string,
  now = Math.floor(Date.now() / 1000),
): BrowserFlow | null {
  const flow = readFlow(value, now);
  return flow && flow.stateHash === hashState(state) && flow.provider === provider ? flow : null;
}
