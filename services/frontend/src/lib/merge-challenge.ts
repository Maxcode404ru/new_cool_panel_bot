export const MERGE_CHALLENGE_COOKIE = "ttx_merge_challenge";
export const MERGE_CHALLENGE_MAX_AGE = 600;

export interface PendingMergeChallenge {
  token: string;
  provider: string;
}

export function parseMergeChallengeCookie(raw: string | undefined): PendingMergeChallenge | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as PendingMergeChallenge).token === "string" &&
      typeof (parsed as PendingMergeChallenge).provider === "string"
    ) {
      return parsed as PendingMergeChallenge;
    }
  } catch {
    // malformed/tampered cookie value
  }
  return null;
}
