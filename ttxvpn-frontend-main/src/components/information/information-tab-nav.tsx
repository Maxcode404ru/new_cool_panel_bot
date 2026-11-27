"use client";

import { buttonVariants } from "@/components/ui/button-variants";
import { SharedHighlight } from "@/components/ui/shared-highlight";
import { cn } from "@/lib/utils";
import type { InformationTab } from "@/lib/information-tabs";

interface InformationTabNavProps {
  tab: InformationTab;
  tabs: { key: InformationTab; label: string }[];
  onTabChange: (tab: InformationTab) => void;
}

export function InformationTabNav({ tab, tabs, onTabChange }: InformationTabNavProps) {
  return (
    <nav className="flex flex-wrap gap-2 px-1 mb-6" aria-label="Information sections">
      {tabs.map((item) => {
        const active = tab === item.key;
        return (
          <button
            key={item.key}
            type="button"
            aria-pressed={active}
            onClick={() => onTabChange(item.key)}
            className={buttonVariants({
              variant: "secondary",
              size: "sm",
              className: cn(
                "relative active:translate-y-0",
                active ? "border-accent-mid text-foreground" : "text-muted-foreground"
              ),
            })}
          >
            {active && (
              <SharedHighlight
                group="information-tab-active"
                className="pointer-events-none absolute inset-0 z-0 rounded-lg bg-muted"
              />
            )}
            <span className="relative z-10">{item.label}</span>
          </button>
        );
      })}
    </nav>
  );
}
