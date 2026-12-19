"use client";

import { cn } from "@/lib/utils";
import type { Translations } from "@/lib/i18n";
import type { AdminPrivilege } from "@/lib/api";

interface PrivilegesSelectProps {
  privileges: AdminPrivilege[] | null;
  selected: number[];
  onChange: (ids: number[]) => void;
  t: Translations["admin_plans"];
}

// Empty selection = visible/purchasable by every privilege (backend default).
export function PrivilegesSelect({ privileges, selected, onChange, t }: PrivilegesSelectProps) {
  function toggle(id: number) {
    onChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id]);
  }

  if (privileges === null) {
    return <p className="text-sm text-muted-foreground">{t.privileges_unavailable}</p>;
  }
  if (privileges.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.privileges_empty}</p>;
  }

  return (
    <div className="flex flex-wrap gap-2">
      {privileges.map((privilege) => {
        const active = selected.includes(privilege.id);
        return (
          <button
            key={privilege.id}
            type="button"
            onClick={() => toggle(privilege.id)}
            className={cn(
              "px-3 py-1.5 rounded-lg text-xs border transition-colors",
              active ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
            )}
          >
            {privilege.name}
          </button>
        );
      })}
    </div>
  );
}
