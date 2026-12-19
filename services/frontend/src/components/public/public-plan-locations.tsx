"use client";
import { useState } from "react";
import type { SquadPlanLocation, SquadLocationGroup } from "@/lib/api/plans";
import { Modal } from "@/components/ui/modal";
import { ModalPresence } from "@/components/ui/modal-motion";

export function PublicPlanLocations({ locations, groups, label, close }: { locations: SquadPlanLocation[]; groups: SquadLocationGroup[] | null; label: string; close: string }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="underline underline-offset-2" onClick={() => setOpen(true)} aria-label={label} aria-haspopup="dialog">{groups ? groups.reduce((count, group) => count + group.locations.length, 0) : locations.length}</button>
    <ModalPresence>{open && <Modal onClose={() => setOpen(false)} closeLabel={close} width="md" panelClassName="max-h-[calc(100dvh-2rem)] overflow-y-auto" labelledBy="public-plan-locations-heading">
      <h2 id="public-plan-locations-heading" className="text-base font-semibold mb-4">{label}</h2>
      {groups ? <div className="space-y-5">{groups.filter((group) => group.locations.length > 0).map((group) => <section key={group.squad_id}><h3 className="text-sm font-semibold mb-2">{group.name}</h3><ul className="space-y-2">{group.locations.map((location) => <li key={location.id} className="flex items-center gap-2 text-sm"><img src={`/api/flags/${encodeURIComponent(location.country_code)}.svg`} alt="" width={28} height={20} className="h-5 w-7 rounded border border-border object-cover" />{location.name}</li>)}</ul></section>)}</div> : <ul className="space-y-2">{locations.map((location) => <li key={location.id} className="flex items-center gap-2 text-sm">
        <img src={`/api/flags/${encodeURIComponent(location.country_code)}.svg`} alt="" width={28} height={20} className="h-5 w-7 rounded border border-border object-cover" />{location.name}
      </li>)}</ul>}
    </Modal>}</ModalPresence>
  </>;
}
