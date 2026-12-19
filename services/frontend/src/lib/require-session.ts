import "server-only";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import {
  SESSION_COOKIE_NAME,
  SESSION_FALLBACK_COOKIE_NAME,
  verifySession,
  type SessionPayload,
} from "@/lib/session";

/** Request session check shared by auth-only public pages and API handlers. */
export async function getRequestSession(): Promise<SessionPayload | null> {
  const store = await cookies();
  const token = store.get(SESSION_COOKIE_NAME)?.value
    ?? store.get(SESSION_FALLBACK_COOKIE_NAME)?.value;
  return token ? verifySession(token) : null;
}

export async function requireRequestSession(nextPath: string): Promise<SessionPayload> {
  const session = await getRequestSession();
  if (!session) redirect(`/login?next=${encodeURIComponent(nextPath)}`);
  return session;
}
