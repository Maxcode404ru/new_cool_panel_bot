import Link from "next/link";
import { User, CreditCard, Wallet, Users, Activity } from "lucide-react";
import type { Translations } from "@/lib/i18n";

export type UserDetailTab = "info" | "subscription" | "balance" | "referrals" | "activity";

interface SidebarProps {
  userId: number;
  active: UserDetailTab;
  t: Translations["admin_users"];
}

const TABS: { key: UserDetailTab; icon: typeof User }[] = [
  { key: "info", icon: User },
  { key: "subscription", icon: CreditCard },
  { key: "balance", icon: Wallet },
  { key: "referrals", icon: Users },
  { key: "activity", icon: Activity },
];

const LABEL_KEY: Record<UserDetailTab, keyof Translations["admin_users"]> = {
  info: "detail_tab_info",
  subscription: "detail_tab_subscription",
  balance: "detail_tab_balance",
  referrals: "detail_tab_referrals",
  activity: "detail_tab_activity",
};

export function DetailSidebar({ userId, active, t }: SidebarProps) {
  return (
    <nav className="flex lg:flex-col gap-1.5 overflow-x-auto scrollbar-hidden lg:w-52 shrink-0">
      {TABS.map(({ key, icon: Icon }) => (
        <Link
          key={key}
          href={`/admin/database/users/${userId}?tab=${key}`}
          className={`flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm whitespace-nowrap transition-colors ${
            active === key
              ? "bg-muted text-foreground border border-border"
              : "text-muted-foreground hover:text-foreground hover:bg-muted/60 border border-transparent"
          }`}
        >
          <Icon size={16} className="shrink-0" />
          {t[LABEL_KEY[key]]}
        </Link>
      ))}
    </nav>
  );
}
