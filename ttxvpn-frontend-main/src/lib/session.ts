import { jwtVerify, type JWTPayload } from "jose";
import { SUPERADMIN_PERMISSION } from "./permissions.ts";

// ── Constants ────────────────────────────────────────────────────────────

export const SESSION_COOKIE_NAME = "ttx_session";

export const SESSION_FALLBACK_COOKIE_NAME = "ttx_session_telegram";

export const REFERRAL_COOKIE_NAME = "ttx_ref";

export const CAMPAIGN_COOKIE_NAME = "ttx_campaign";

// ── Types ────────────────────────────────────────────────────────────────

export interface SessionPayload extends JWTPayload {
  sub: string; // telegram_id as string
  permissions: string[];
  client_context?: string;
}

// ── Verification ─────────────────────────────────────────────────────────

function getSecretKey(): Uint8Array {
  const secret = process.env.JWT_SECRET;
  if (!secret) {
    throw new Error("JWT_SECRET is not configured");
  }
  return new TextEncoder().encode(secret);
}

function normalizePermissions(payload: JWTPayload): string[] | null {
  if (Array.isArray(payload.permissions) && payload.permissions.every((p) => typeof p === "string")) {
    return payload.permissions;
  }
  if (typeof payload.is_admin === "boolean") {
    return payload.is_admin ? [SUPERADMIN_PERMISSION] : [];
  }
  return null;
}

export async function verifySession(token: string): Promise<SessionPayload | null> {
  try {
    const { payload } = await jwtVerify(token, getSecretKey(), { algorithms: ["HS256"] });
    const permissions = normalizePermissions(payload);
    if (typeof payload.sub !== "string" || permissions === null) {
      return null;
    }
    return { ...payload, sub: payload.sub, permissions } satisfies SessionPayload;
  } catch {
    return null;
  }
}
