"use client";

import Link from "next/link";
import { Bot, Bell, CreditCard, Download, Gauge, KeyRound, Palette, ShieldCheck, UsersRound, Wrench, type LucideIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { NavIcon } from "@/components/cabinet/nav-icon";
import { cn } from "@/lib/utils";

export type AdminSectionIcon = "bell" | "bot" | "credit-card" | "download" | "gauge" | "key" | "palette" | "shield" | "users" | "wrench";

export interface AdminSectionSidebarItem {
  href: string;
  label: string;
  icon: AdminSectionIcon;
  active: boolean;
}

interface AdminSectionSidebarProps {
  items: AdminSectionSidebarItem[];
  ariaLabel: string;
  onNavigate?: (href: string) => void;
}

const ICONS: Record<AdminSectionIcon, LucideIcon> = {
  bell: Bell,
  bot: Bot,
  "credit-card": CreditCard,
  download: Download,
  gauge: Gauge,
  key: KeyRound,
  palette: Palette,
  shield: ShieldCheck,
  users: UsersRound,
  wrench: Wrench,
};

export function AdminSectionSidebar({ items, ariaLabel, onNavigate }: AdminSectionSidebarProps) {
  return (
    <Card padding="sm" className="w-full lg:w-56 shrink-0">
      <nav aria-label={ariaLabel} className="flex flex-col gap-1.5">
        {items.map(({ href, label, icon, active }) => {
          const Icon = ICONS[icon];
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? "page" : undefined}
              data-no-route-progress={onNavigate ? "true" : undefined}
              onClick={(event) => {
                if (!onNavigate) return;
                event.preventDefault();
                onNavigate(href);
              }}
              className={cn(
                "flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm transition-colors",
                active
                  ? "bg-muted text-foreground border border-border"
                  : "text-muted-foreground hover:text-foreground hover:bg-muted/60 border border-transparent"
              )}
            >
              <NavIcon size={17} activeSize={19} active={active}>
                <Icon size={17} className="size-full" />
              </NavIcon>
              {label}
            </Link>
          );
        })}
      </nav>
    </Card>
  );
}
