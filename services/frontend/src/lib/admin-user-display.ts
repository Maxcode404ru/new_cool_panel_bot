export interface AdminUserDisplayFields {
  telegram_id: number | null;
  first_name: string | null;
  last_name: string | null;
  openid_display_name: string | null;
  openid_email: string | null;
}

function nonEmpty(value: string | null | undefined): string | null {
  const normalized = value?.trim();
  return normalized || null;
}

export function formatAdminUserDisplayName(user: AdminUserDisplayFields): string {
  const telegramName = [user.first_name, user.last_name]
    .map((value) => nonEmpty(value))
    .filter((value): value is string => value !== null)
    .join(" ");

  return nonEmpty(telegramName) ?? nonEmpty(user.openid_display_name) ?? "—";
}

export function formatAdminUserIdentity(user: AdminUserDisplayFields): string {
  return user.telegram_id != null ? String(user.telegram_id) : nonEmpty(user.openid_email) ?? "—";
}
