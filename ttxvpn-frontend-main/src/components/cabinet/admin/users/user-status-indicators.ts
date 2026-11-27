import { createElement } from "react";

export interface AdminUserStatusFields {
  is_banned: boolean;
  telegram_id: number | null;
  bot_blocked: boolean;
}

export type AdminUserStatus = "active" | "banned" | "traitor";

export function getAdminUserStatus(user: AdminUserStatusFields): AdminUserStatus {
  if (user.is_banned) return "banned";
  if (user.telegram_id != null && user.bot_blocked) return "traitor";
  return "active";
}

export function AdminBotBlockedBadge({
  user,
  badge,
}: {
  user: AdminUserStatusFields;
  badge: React.ReactNode;
}) {
  if (getAdminUserStatus(user) !== "traitor") return null;
  return badge;
}

const STATUS_STYLE: Record<AdminUserStatus, string> = {
  active: "text-green-500 border-green-500/30 bg-green-500/10",
  banned: "text-accent-bright border-accent-bright/30 bg-accent-bright/10",
  traitor: "text-amber-500 border-amber-500/30 bg-amber-500/10",
};

export function AdminUserStatusIndicator({
  user,
  labels,
}: {
  user: AdminUserStatusFields;
  labels: Record<AdminUserStatus, string>;
}) {
  const status = getAdminUserStatus(user);
  return createElement(
    "div",
    {
      className: `inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border text-sm font-medium ${STATUS_STYLE[status]}`,
    },
    createElement("span", { className: "w-1.5 h-1.5 rounded-full bg-current" }),
    labels[status],
  );
}
