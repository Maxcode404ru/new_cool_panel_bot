import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import type { Translations } from "@/lib/i18n";
import type { AdminUserListItem } from "@/lib/api";
import { formatAdminUserDisplayName, formatAdminUserIdentity } from "@/lib/admin-user-display";
import { AdminBotBlockedBadge } from "@/components/cabinet/admin/users/user-status-indicators";

interface UserListProps {
  items: AdminUserListItem[] | null;
  t: Translations["admin_users"];
}

function statusDotColor(status: AdminUserListItem["subscription_status"]): string {
  if (status === "active") return "bg-green-500";
  if (status === "expired") return "bg-amber-500";
  return "bg-border";
}

export function UserList({ items, t }: UserListProps) {
  if (items === null) {
    return <p className="text-sm text-muted-foreground">{t.list_unavailable}</p>;
  }
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.list_empty}</p>;
  }

  return (
    <div className="space-y-2">
      {items.map((item) => {
        const displayName = formatAdminUserDisplayName(item);
        return (
          <Link
            key={item.id}
            href={`/admin/database/users/${item.id}`}
            className="bg-muted/90 border border-border rounded-lg p-3 flex items-center justify-between gap-3 transition-colors hover:border-accent-mid hover:bg-muted"
          >
            <div className="flex items-center gap-3 min-w-0">
              <span className="text-xs text-muted-foreground shrink-0">#{item.id}</span>
              <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${statusDotColor(item.subscription_status)}`} />
              <div className="min-w-0">
                <div className="text-sm font-medium truncate">{displayName}</div>
                <div className="text-xs text-muted-foreground">
                  {item.telegram_id != null ? t.row_telegram_id : t.row_email}: {formatAdminUserIdentity(item)}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {item.is_banned && <Badge variant="accent">{t.badge_banned}</Badge>}
              <AdminBotBlockedBadge
                user={item}
                badge={<Badge variant="muted">{t.badge_bot_blocked}</Badge>}
              />
              {item.username && <span className="text-xs text-muted-foreground">@{item.username}</span>}
            </div>
          </Link>
        );
      })}
    </div>
  );
}
