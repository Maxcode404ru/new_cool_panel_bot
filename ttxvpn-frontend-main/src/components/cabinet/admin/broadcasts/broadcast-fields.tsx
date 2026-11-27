"use client";

import type { Translations } from "@/lib/i18n";
import type { AdminCampaign, AdminPrivilege, BroadcastTargetCategory } from "@/lib/api";
import { needsTargetRef } from "@/lib/broadcast-edit";

export const TARGET_CATEGORIES: BroadcastTargetCategory[] = ["all", "active", "no_subscription", "trial", "expired", "campaign", "privilege"];

export function broadcastInputClass() {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
}

interface BroadcastTargetFieldsProps {
  category: BroadcastTargetCategory;
  refId: number | null;
  campaigns: AdminCampaign[] | null;
  privileges: AdminPrivilege[] | null;
  t: Translations["admin_broadcasts"];
  onChange: (category: BroadcastTargetCategory, refId: number | null) => void;
  stacked?: boolean;
}

export function BroadcastTargetFields({
  category,
  refId,
  campaigns,
  privileges,
  t,
  onChange,
  stacked = false,
}: BroadcastTargetFieldsProps) {
  const refLabel = category === "campaign" ? t.field_target_campaign : t.field_target_privilege;

  return (
    <div className={stacked ? "space-y-4" : "grid sm:grid-cols-2 gap-4"}>
      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_target}</label>
        <select
          value={category}
          onChange={(e) => onChange(e.target.value as BroadcastTargetCategory, null)}
          className={broadcastInputClass()}
        >
          {TARGET_CATEGORIES.map((option) => (
            <option key={option} value={option}>
              {t[`target_${option}`]}
            </option>
          ))}
        </select>
      </div>

      {needsTargetRef(category) && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{refLabel}</label>
          <select
            value={refId ?? ""}
            onChange={(e) => onChange(category, e.target.value ? Number(e.target.value) : null)}
            className={broadcastInputClass()}
          >
            <option value="" disabled>
              {refLabel}
            </option>
            {category === "campaign" &&
              campaigns?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            {category === "privilege" &&
              privileges?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
          </select>
        </div>
      )}
    </div>
  );
}
