import type { CabinetProfile } from "@/lib/api";

/**
 * Single uppercase letter shown when the user has no profile photo: the
 * first letter of the Telegram name, then @username, then email, then the
 * fallback display name. "?" when nothing usable exists.
 */
export function profileAvatarInitial(
  profile: Pick<CabinetProfile, "first_name" | "last_name" | "username" | "email">,
  fallbackDisplayName: string,
): string {
  const source =
    [profile.first_name, profile.last_name].filter(Boolean).join(" ").trim()
    || profile.username?.trim()
    || profile.email?.trim()
    || fallbackDisplayName.trim();

  const letter = source.charAt(0).toUpperCase();
  return letter || "?";
}

/**
 * Avatar URL guard: only a https photo URL is rendered, anything else (empty,
 * non-https, junk) falls back to the initial.
 */
export function profileAvatarUrl(photoUrl: string | null | undefined): string | null {
  const value = photoUrl?.trim();
  return value && value.startsWith("https://") ? value : null;
}
