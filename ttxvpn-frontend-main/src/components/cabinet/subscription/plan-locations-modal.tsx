"use client";

import type { Translations } from "@/lib/i18n";
import type { CabinetPlanLocationCategory } from "@/lib/api";
import { Modal } from "@/components/ui/modal";
import { PlanLocationIcon } from "@/components/cabinet/subscription/plan-location-icon";

interface PlanLocationsModalProps {
  planId: number;
  categories: CabinetPlanLocationCategory[];
  t: Translations["subscription"];
  onClose: () => void;
}

export function PlanLocationsModal({ planId, categories, t, onClose }: PlanLocationsModalProps) {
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
        {categories.map((category, categoryIndex) => (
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
