"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { AdminSquad } from "@/lib/api/admin-plans";
import type { Locale } from "@/lib/i18n";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card } from "@/components/ui/card";
import { useRouter } from "next/navigation";
import { GripVertical } from "lucide-react";
import { moveItem } from "@/lib/reorder-items";
import { adminLocationInput } from "@/lib/admin-location-input";
import { useAdminPermission } from "@/components/cabinet/admin/admin-permissions-provider";

type Location = { id: number; squad_id: string; name: string; country_code: string; sort_order: number };
type Flag = { code: string; name: string };
const inputClass = "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
const copy = {
  ru: { deleted_squads: "Недоступные сквады", refresh_failed: "Порядок сохранён, но обновить список не удалось. Обновите страницу.", stale: "Порядок изменился. Обновите список и попробуйте ещё раз.", order_failed: "Не удалось сохранить порядок. Обновите список и повторите.", up: "Вверх", down: "Вниз", drag: "Перетащите для изменения порядка", title: "Локации", name: "Название", squad: "Сквад", flag: "Флаг", order: "Порядок", add: "Добавить", save: "Сохранить", cancel: "Отмена", edit: "Изменить", delete: "Удалить", confirm: "Удалить локацию?", empty: "Локаций пока нет", unavailable: "Не удалось загрузить каталог локаций, флагов или сквадов.", saved: "Сохранено", generic: "Не удалось сохранить локацию.", flag_not_found: "Флаг не найден.", location_not_found: "Локация не найдена. Обновите страницу.", duplicate_location: "Локация с таким названием уже есть в этом скваде.", unknown_flag_code: "Выберите флаг из каталога.", invalid_location_name: "Введите корректное название.", invalid_squad_id: "Выберите действующий сквад.", invalid_location_sort_order: "Укажите корректный порядок." },
  en: { deleted_squads: "Unavailable squads", refresh_failed: "The order was saved, but the list could not be refreshed. Reload the page.", stale: "The order changed. Refresh the list and try again.", order_failed: "Could not save the order. Refresh and try again.", up: "Move up", down: "Move down", drag: "Drag to reorder", title: "Locations", name: "Name", squad: "Squad", flag: "Flag", order: "Order", add: "Add", save: "Save", cancel: "Cancel", edit: "Edit", delete: "Delete", confirm: "Delete this location?", empty: "No locations yet", unavailable: "Could not load locations, flags or squads.", saved: "Saved", generic: "Could not save the location.", flag_not_found: "Flag not found.", location_not_found: "Location not found. Refresh the page.", duplicate_location: "A location with this name already exists in this squad.", unknown_flag_code: "Choose a flag from the catalog.", invalid_location_name: "Enter a valid name.", invalid_squad_id: "Choose a valid squad.", invalid_location_sort_order: "Enter a valid order." },
};
function LocationFlag({ code, missing }: { code: string; missing: string }) {
  const [failed, setFailed] = useState(false);
  return failed ? <span className="text-xs text-muted-foreground">{missing} ({code})</span> : <img src={`/api/flags/${encodeURIComponent(code)}.svg`} alt="" width={28} height={20} onError={() => setFailed(true)} className="h-5 w-7 rounded border border-border object-cover" />;
}
export function LocationsManager({ squads, initialSquad, lang }: { squads: AdminSquad[] | null; initialSquad: string; lang: Locale }) {
  const t = copy[lang];
  const router = useRouter();
  const dragging = useRef<{ kind: "squads" | "locations"; id: string | number; squad?: string } | null>(null);
  const [orderedSquads, setOrderedSquads] = useState(squads);
  const [locations, setLocations] = useState<Location[] | null>(null);
  const [flags, setFlags] = useState<Flag[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [selectedSquad, setSelectedSquad] = useState(initialSquad);
  const [squad, setSquad] = useState(initialSquad);
  const [flag, setFlag] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const canManage = useAdminPermission("admin.commerce.locations.manage");
  const canManageSquads = useAdminPermission("admin.commerce.plans.manage");
  async function load() {
    const read = async (url: string) => {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error();
      return response.json();
    };
    const [locationResult, flagResult] = await Promise.allSettled([
      read("/api/cabinet/admin/locations"), read("/api/flags"),
    ]);
    if (locationResult.status === "fulfilled") setLocations(locationResult.value);
    if (flagResult.status === "fulfilled") setFlags(flagResult.value);
    const ok = locationResult.status === "fulfilled" && flagResult.status === "fulfilled";
    setFailed(!ok);
    return ok;
  }
  useEffect(() => { void load(); }, []);
  function reset(nextSquad = selectedSquad) { setEditing(null); setName(""); setSquad(nextSquad); setFlag(""); }
  function selectSquad(next: string) { setSelectedSquad(next); reset(next); setMessage(""); }
  async function submit(event: FormEvent) {
    event.preventDefault(); setPending(true); setMessage("");
    try {
      const response = await fetch(editing === null ? "/api/cabinet/admin/locations" : `/api/cabinet/admin/locations/${editing}`, {
        method: editing === null ? "POST" : "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(adminLocationInput(squad, name, flag)),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const key = body?.error as keyof typeof t;
        setMessage(key && key in t ? t[key] : t.generic); return;
      }
      reset(); await load(); setMessage(t.saved);
    } catch { setMessage(t.generic); } finally { setPending(false); }
  }
  async function remove(id: number) {
    if (!window.confirm(t.confirm)) return;
    setPending(true); setMessage("");
    try {
      const response = await fetch(`/api/cabinet/admin/locations/${id}`, { method: "DELETE" });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const key = body?.error as keyof typeof t;
        setMessage(key && key in t ? t[key] : t.generic); return;
      }
      if (editing === id) reset(); await load();
    } catch { setMessage(t.generic); } finally { setPending(false); }
  }
  async function reorder(kind: "squads" | "locations", from: number, to: number) {
    if (pending) return;
    const current: (string | number)[] = kind === "squads" ? (orderedSquads ?? []).map((item) => item.id) : (locations ?? []).filter((item) => item.squad_id === selectedSquad).map((item) => item.id);
    if (from === to || from < 0 || to < 0 || from >= current.length || to >= current.length) return;
    const next = moveItem(current, from, to);
    setPending(true); setMessage("");
    let saved = false;
    try {
      const payload = kind === "squads" ? { expected_squad_ids: current, squad_ids: next } : { squad_id: selectedSquad, expected_location_ids: current, location_ids: next };
      const response = await fetch(`/api/cabinet/admin/${kind}/order`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const success = response.ok;
      saved = success;
      setMessage(success ? t.saved : response.status === 409 ? t.stale : t.order_failed);
      const [squadResult, locationsRefreshed] = await Promise.all([
        fetch("/api/cabinet/admin/squads", { cache: "no-store" }).catch(() => null),
        load(),
      ]);
      if (squadResult?.ok) setOrderedSquads(await squadResult.json());
      router.refresh();
      if (success && (!squadResult?.ok || !locationsRefreshed)) setMessage(t.refresh_failed);
    } catch { setMessage(saved ? t.refresh_failed : t.order_failed); if (saved) router.refresh(); } finally { setPending(false); }
  }
  const visibleLocations = locations?.filter((item) => item.squad_id === selectedSquad) ?? [];
  const orphanSquads = [...new Set((locations ?? []).map((item) => item.squad_id))].filter((id) => !orderedSquads?.some((item) => item.id === id));
  useEffect(() => {
    if (!locations) return;
    const available = [...(orderedSquads ?? []).map((item) => item.id), ...locations.map((item) => item.squad_id)];
    if (!available.includes(selectedSquad)) {
      const next = available[0] ?? "";
      setSelectedSquad(next);
      setSquad(next);
      setEditing(null);
    }
  }, [locations, orderedSquads, selectedSquad]);
  function drop(event: React.DragEvent, kind: "squads" | "locations", to: number) {
    event.preventDefault();
    const source = dragging.current;
    dragging.current = null;
    if (!source || source.kind !== kind || (kind === "locations" && source.squad !== selectedSquad)) return;
    const from = kind === "squads" ? (orderedSquads ?? []).findIndex((item) => item.id === source.id) : visibleLocations.findIndex((item) => item.id === source.id);
    if (from >= 0) void reorder(kind, from, to);
  }
  return <div className="space-y-6 max-w-3xl">
    <h1 className="text-2xl font-bold tracking-tight">{t.title}</h1>
    {(failed || squads === null) && <p role="alert" className="text-sm text-accent-bright">{t.unavailable}</p>}
    <div className="flex flex-col lg:flex-row items-start gap-6">
    {(orderedSquads || orphanSquads.length > 0) && <Card padding="sm" className="w-full lg:w-56 shrink-0"><nav aria-label={t.squad}><ul className="space-y-1.5">{(orderedSquads ?? []).map((item, index) => <li key={item.id} draggable={!pending && canManageSquads} onDragStart={(event) => { dragging.current = { kind: "squads", id: item.id }; event.dataTransfer.setData("text/plain", "squad"); }} onDragEnd={() => { dragging.current = null; }} onDragOver={(event) => event.preventDefault()} onDrop={(event) => drop(event, "squads", index)} className="flex items-center gap-1 rounded-lg border border-border p-1">
      <GripVertical size={16} aria-hidden="true" className="shrink-0 cursor-grab text-muted-foreground" />
      <button type="button" className={`min-w-0 flex-1 truncate rounded px-2 py-2 text-left text-sm ${selectedSquad === item.id ? "bg-muted text-foreground" : "text-muted-foreground"}`} aria-current={selectedSquad === item.id ? "page" : undefined} onClick={() => selectSquad(item.id)}>{item.name}</button>
      <button type="button" disabled={pending || !canManageSquads || index === 0} aria-label={`${t.up}: ${item.name}`} onClick={() => void reorder("squads", index, index - 1)} className="h-8 w-8 rounded text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-bright disabled:opacity-30">↑</button>
      <button type="button" disabled={pending || !canManageSquads || index === (orderedSquads?.length ?? 0) - 1} aria-label={`${t.down}: ${item.name}`} onClick={() => void reorder("squads", index, index + 1)} className="h-8 w-8 rounded text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-bright disabled:opacity-30">↓</button>
    </li>)}</ul>{orphanSquads.length > 0 && <div className="mt-4 border-t border-border pt-3"><p className="px-2 text-xs text-muted-foreground">{t.deleted_squads}</p><ul>{orphanSquads.map((id) => <li key={id}><button type="button" aria-current={selectedSquad === id ? "page" : undefined} onClick={() => selectSquad(id)} className={`w-full truncate rounded px-2 py-2 text-left text-sm ${selectedSquad === id ? "bg-muted text-foreground" : "text-muted-foreground"}`}>{id}</button></li>)}</ul></div>}</nav></Card>}
    <div className="w-full min-w-0 flex-1 space-y-6">
    <Card><form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
      <label className="text-sm">{t.name}<input className={inputClass} required maxLength={128} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="text-sm">{t.squad}<select className={inputClass} required value={squad} onChange={(e) => setSquad(e.target.value)}><option value="">—</option>{orphanSquads.includes(squad) && <option value={squad}>{squad}</option>}{orderedSquads?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <label className="text-sm">{t.flag}<select className={inputClass} required value={flag} onChange={(e) => setFlag(e.target.value)}><option value="">—</option>{flags?.map((f) => <option key={f.code} value={f.code}>{f.name} ({f.code})</option>)}</select></label>
      <div className="flex gap-2"><button className={buttonVariants({ variant: "primary", size: "sm" })} disabled={pending || !canManage || !flags || !squads || (editing === null && orphanSquads.includes(squad))}>{editing === null ? t.add : t.save}</button>{editing !== null && <button type="button" className={buttonVariants({ variant: "secondary", size: "sm" })} onClick={() => reset()}>{t.cancel}</button>}</div>
      {message && <p role="status" className="text-sm">{message}</p>}
    </form></Card>
    {locations && visibleLocations.length === 0 && <p className="text-sm text-muted-foreground">{t.empty}</p>}
    <ul className="space-y-2">{visibleLocations.map((location, index) => <li key={location.id} draggable={!pending && canManage} onDragStart={(event) => { dragging.current = { kind: "locations", id: location.id, squad: selectedSquad }; event.dataTransfer.setData("text/plain", "location"); }} onDragEnd={() => { dragging.current = null; }} onDragOver={(event) => event.preventDefault()} onDrop={(event) => drop(event, "locations", index)}><Card className="flex flex-wrap items-center gap-3">
      <GripVertical size={16} aria-label={t.drag} className="shrink-0 cursor-grab text-muted-foreground" />
      <LocationFlag key={location.country_code} code={location.country_code} missing={t.flag_not_found} />
      <span className="flex-1 text-sm">{location.name} <span className="text-muted-foreground">· {orderedSquads?.find((s) => s.id === location.squad_id)?.name ?? location.squad_id}</span></span>
      <button type="button" disabled={pending || !canManage || index === 0} aria-label={`${t.up}: ${location.name}`} onClick={() => void reorder("locations", index, index - 1)} className="h-8 w-8 rounded text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-bright disabled:opacity-30">↑</button>
      <button type="button" disabled={pending || !canManage || index === visibleLocations.length - 1} aria-label={`${t.down}: ${location.name}`} onClick={() => void reorder("locations", index, index + 1)} className="h-8 w-8 rounded text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-bright disabled:opacity-30">↓</button>
      <button type="button" disabled={pending || !canManage} className={buttonVariants({ variant: "secondary", size: "sm" })} onClick={() => { setEditing(location.id); setName(location.name); setSquad(location.squad_id); setFlag(location.country_code); setMessage(""); }}>{t.edit}</button>
      <button type="button" disabled={pending || !canManage} className={buttonVariants({ variant: "secondary", size: "sm" })} onClick={() => void remove(location.id)}>{t.delete}</button>
    </Card></li>)}</ul>
    </div></div>
  </div>;
}
