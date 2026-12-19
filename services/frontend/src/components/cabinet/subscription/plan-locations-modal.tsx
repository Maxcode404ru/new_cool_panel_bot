"use client";

import type { Translations } from "@/lib/i18n";
import type { CabinetPlanLocationCategory, SquadPlanLocation, SquadLocationGroup } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { PlanLocationIcon } from "@/components/cabinet/subscription/plan-location-icon";

interface PlanLocationsModalProps {
  planId: number;
  categories: CabinetPlanLocationCategory[];
  locations: SquadPlanLocation[] | null;
  groups: SquadLocationGroup[] | null;
  t: Translations["subscription"];
  onClose: () => void;
}

export function PlanLocationsModal({ planId, categories, locations, groups, t, onClose }: PlanLocationsModalProps) {
  return (
    <Modal
      onClose={onClose}
      closeLabel={t.checkout_modal_close_button}
      width="md"
      panelClassName="max-h-[calc(100dvh-2rem)] overflow-y-auto"
      labelledBy="plan-locations-heading"
    >
      <h2 id="plan-locations-heading" className="text-base font-semibold mb-4 pr-8">
        {t.plan_locations_modal_title}
      </h2>
      <div className="space-y-5">
        {groups ? groups.map((group) => <section key={group.squad_id}>
          <h3 className="text-sm font-semibold mb-2">{group.name}</h3>
          <ul className="space-y-2">{group.locations.map((location) => <li key={location.id} className="flex items-center gap-2 text-sm"><img src={`/api/flags/${encodeURIComponent(location.country_code)}.svg`} alt="" width={28} height={20} className="h-5 w-7 rounded border border-border object-cover" /><span>{location.name}</span></li>)}</ul>
        </section>) : locations ? <ul className="space-y-2">{locations.map((location) => (
          <li key={location.id} className="flex items-center gap-2 text-sm">
            <img src={`/api/flags/${encodeURIComponent(location.country_code)}.svg`} alt="" width={28} height={20} className="h-5 w-7 rounded border border-border object-cover" />
            <span>{location.name}</span>
          </li>
        ))}</ul> : categories.map((category, categoryIndex) => (
          <section key={`${category.name}-${categoryIndex}`}>
            <h3 className="text-sm font-semibold mb-2">{category.name}</h3>
            <ul className="space-y-2">
              {category.locations.map((location) => (
                <li key={location.id} className="flex items-center gap-2 text-sm text-foreground">
                  <PlanLocationIcon
                    planId={planId}
                    locationId={location.id}
                    iconRevision={location.icon_revision}
                    alt=""
                  />
                  <span className="min-w-0 break-words">{location.name}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </Modal>
  );
}
