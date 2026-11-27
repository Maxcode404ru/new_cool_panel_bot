"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { formatDate, formatTimeDate } from "@/lib/format";
import { ModalPresence } from "@/components/ui/modal-motion";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetDevice } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { DeviceManagementPanel, type DeviceManagementPanelProps } from "@/components/cabinet/subscription/device-management-panel";

interface DeviceListProps {
  devices: CabinetDevice[] | null;
  management: Omit<DeviceManagementPanelProps, "onClose"> | null;
  t: Translations["subscription"];
  lang: Locale;
}

export function DeviceList({ devices, management, t, lang }: DeviceListProps) {
  const router = useRouter();
  const [items, setItems] = useState(devices ?? []);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [manageOpen, setManageOpen] = useState(false);

  useEffect(() => {
    setItems(devices ?? []);
  }, [devices]);

  function startEdit(device: CabinetDevice) {
    setEditing(device.hwid);
    setDraft(device.alias ?? "");
    setError(null);
    setNotice(null);
  }

  async function saveAlias(hwid: string) {
    setPending(hwid);
    setError(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/cabinet/devices/${encodeURIComponent(hwid)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ alias: draft }),
      });
      if (!res.ok) throw new Error("rename failed");
      const updated: CabinetDevice = await res.json();
      setItems((prev) => prev.map((d) => (d.hwid === hwid ? updated : d)));
      setEditing(null);
    } catch {
      setError(t.device_rename_error);
    } finally {
      setPending(null);
    }
  }

  async function removeDevice(hwid: string) {
    if (!window.confirm(t.device_delete_confirm)) return;
    setPending(hwid);
    setError(null);
    setNotice(null);
    try {
      const res = await fetch(`/api/cabinet/devices/${encodeURIComponent(hwid)}`, { method: "DELETE" });
      if (!res.ok) throw new Error("delete failed");
      const result: { already_absent?: boolean } = await res.json();
      setItems((prev) => prev.filter((d) => d.hwid !== hwid));
      setNotice(result.already_absent ? t.device_delete_already_absent : t.device_delete_success);
    } catch {
      setError(t.device_delete_error);
    } finally {
      setPending(null);
    }
  }

  return (
    <Card>
      <div className="mb-4">
        <h2 className="text-base font-semibold">{t.devices_heading}</h2>
      </div>

      {devices === null ? (
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">{t.devices_unavailable}</p>
          <button
            type="button"
            onClick={() => router.refresh()}
            className={buttonVariants({ variant: "secondary", size: "sm" })}
          >
            {t.devices_retry}
          </button>
        </div>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t.devices_empty}</p>
      ) : (
        <ul className="space-y-2">
          {items.map((device) => (
            <li
              key={device.hwid}
              className="flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-background/40 p-3 sm:flex-row sm:items-center sm:justify-between"
            >
              {editing === device.hwid ? (
                <input
                  autoFocus
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder={t.device_alias_placeholder}
                  className="w-full min-w-0 flex-1 rounded-md border border-border bg-background/60 px-2 py-1 text-sm focus:border-accent-mid focus:outline-hidden"
                />
              ) : (
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium truncate">
                    {device.alias || device.model || t.device_default_name}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    {t.device_connected_label} {formatDate(device.connected_at, lang)}
                  </div>
                </div>
              )}

              <div className="flex min-w-0 w-full flex-col items-stretch gap-2 sm:w-auto sm:flex-row sm:items-center sm:justify-end sm:gap-3">
                {device.updated_at && (
                  <span className="min-w-0 w-full truncate text-xs text-muted-foreground sm:w-auto sm:max-w-64">
                    {t.device_last_activity_label} {formatTimeDate(device.updated_at)}
                  </span>
                )}
                <div className="flex w-full min-w-0 flex-wrap items-center gap-1 sm:w-auto sm:shrink-0">
                  {editing === device.hwid ? (
                    <>
                      <button
                        type="button"
                        onClick={() => saveAlias(device.hwid)}
                        disabled={pending === device.hwid}
                        className="flex-1 rounded-md border border-border px-2 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50 sm:flex-none"
                      >
                        {t.device_save_button}
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditing(null)}
                        className="flex-1 rounded-md border border-border px-2 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground sm:flex-none"
                      >
                        {t.device_cancel_button}
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => startEdit(device)}
                        className="flex-1 rounded-md border border-border px-2 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground sm:flex-none"
                      >
                        {t.device_edit_button}
                      </button>
                      <button
                        type="button"
                        onClick={() => removeDevice(device.hwid)}
                        disabled={pending === device.hwid}
                        className="flex-1 rounded-md border border-border px-2 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50 sm:flex-none"
                      >
                        {t.device_remove_button}
                      </button>
                    </>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      {notice && <p className="mt-3 text-xs text-green-500">{notice}</p>}
      {error && <p className="mt-3 text-xs text-accent-bright">{error}</p>}

      <ModalPresence>
        {management && manageOpen && (
          <DeviceManagementPanel
            key="device-management"
            {...management}
            onClose={() => setManageOpen(false)}
          />
        )}
      </ModalPresence>

      <div className="mt-4 flex flex-col items-stretch gap-2 sm:flex-row sm:items-center">
        <Link
          href="/subscription/connect"
          className={buttonVariants({ variant: "primary", size: "sm", className: "w-full whitespace-nowrap sm:w-auto" })}
        >
          {t.connect_device_button}
        </Link>
        {management && (
          <button
            type="button"
            onClick={() => setManageOpen((open) => !open)}
            aria-haspopup="dialog"
            className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full whitespace-nowrap sm:w-auto" })}
          >
            {t.manage_slots_button}
          </button>
        )}
      </div>
    </Card>
  );
}
