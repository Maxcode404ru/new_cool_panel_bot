import "server-only";

import { cookies } from "next/headers";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";

export async function getOptionalSessionToken(): Promise<string | undefined> {
  const raw = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!raw || !(await verifySession(raw))) return undefined;
  return raw;
}
