"use client";

import { cn } from "@/lib/utils";
import type { Translations } from "@/lib/i18n";
import type { AdminSquad } from "@/lib/api";

interface SquadsSelectProps {
  squads: AdminSquad[] | null;
  selected: string[];
  onChange: (ids: string[]) => void;
  t: Translations["admin_plans"];
}

export function SquadsSelect({ squads, selected, onChange, t }: SquadsSelectProps) {
  function toggle(id: string) {
    onChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id]);
  }

  if (squads === null) {
    return <p className="text-sm text-muted-foreground">{t.squads_unavailable}</p>;
  }
  if (squads.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.squads_empty}</p>;
  }

  return (
    <div className="flex flex-wrap gap-2">
      {squads.map((squad) => {
        const active = selected.includes(squad.id);
        return (
          <button
            key={squad.id}
            type="button"
            onClick={() => toggle(squad.id)}
            className={cn(
              "px-3 py-1.5 rounded-lg text-xs border transition-colors",
              active ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
            )}
          >
            {squad.name}
          </button>
        );
      })}
    </div>
  );
}
