import "server-only";
import {
  BackendError,
  backendFetch,
  readErrorDetailUnknown,
} from "./client";
import type {
  TurnstileChallengeResponse,
  TurnstilePublicConfig,
  TurnstileVerifyResponse,
} from "@/lib/turnstile";
import { parseRetryAfterSeconds } from "@/lib/response-status";

function throwTurnstileError(res: Response, message: string): never {
  throw new BackendError(
    res.status,
    message,
    undefined,
    parseRetryAfterSeconds(res.headers.get("retry-after")),
  );
}

export async function fetchTurnstileConfig(): Promise<TurnstilePublicConfig> {
  const res = await backendFetch("/security/turnstile/config", { method: "GET" });
  if (!res.ok) {
    throw new BackendError(
      res.status,
      "Failed to fetch Turnstile configuration",
      await readErrorDetailUnknown(res),
      parseRetryAfterSeconds(res.headers.get("retry-after")),
    );
  }
  return res.json() as Promise<TurnstilePublicConfig>;
}

export async function createTurnstileChallenge(token?: string): Promise<TurnstileChallengeResponse> {
  const res = await backendFetch("/security/turnstile/challenge", {
    method: "POST",
    token,
  });
  if (!res.ok) throwTurnstileError(res, "Failed to create Turnstile challenge");
  return res.json() as Promise<TurnstileChallengeResponse>;
}

export async function verifyTurnstileChallenge(
  token: string | undefined,
  input: { token: string; challenge: string },
): Promise<TurnstileVerifyResponse> {
  const res = await backendFetch("/security/turnstile/verify", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(
      res.status,
      "Failed to verify Turnstile challenge",
      await readErrorDetailUnknown(res),
      parseRetryAfterSeconds(res.headers.get("retry-after")),
    );
  }
  return res.json() as Promise<TurnstileVerifyResponse>;
}
