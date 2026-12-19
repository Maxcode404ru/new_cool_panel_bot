"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { formatDate, formatDateTime } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminUserDevice } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface AdminDeviceListProps {
  userId: number;
  devices: AdminUserDevice[] | null;
  lang: Locale;
  t: Translations["admin_users"];
}

export function AdminDeviceList({ userId, devices, lang, t }: AdminDeviceListProps) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function resetAll() {
    if (!window.confirm(t.detail_devices_reset_confirm)) return;
    setPending(true);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${userId}/devices/reset`, { method: "POST" });
      if (!res.ok) throw new Error("reset failed");
      router.refresh();
    } catch {
      setError(t.detail_action_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <Card>
      <div className="flex items-center justify-between gap-2 mb-4">
        <h2 className="text-base font-semibold">{t.detail_devices_heading}</h2>
        <div className="flex items-center gap-2">
          <Can permission="admin.database.manage">
            <button
              type="button"
              onClick={resetAll}
              disabled={pending || !devices || devices.length === 0}
              className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
              aria-label={t.detail_devices_reset_button}
              title={t.detail_devices_reset_button}
            >
              {t.detail_devices_reset_button}
            </button>
          </Can>
          <button
            type="button"
            onClick={() => router.refresh()}
            className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
            aria-label={t.detail_devices_refresh_button}
            title={t.detail_devices_refresh_button}
          >
            {t.detail_devices_refresh_button}
          </button>
        </div>
      </div>

      {devices === null ? (
        <p className="text-sm text-muted-foreground">{t.detail_unavailable}</p>
      ) : devices.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t.detail_devices_empty}</p>
      ) : (
        <ul className="space-y-2">
          {devices.map((device) => {
            const displayName = device.alias || device.original_name || device.hwid;
            const showOriginal = device.original_name && device.alias && device.alias !== device.original_name;
            return (
              <li
                key={device.hwid}
                className="bg-background/40 border border-border rounded-lg p-3 flex items-center justify-between gap-3"
              >
                <div className="min-w-0">
                  <div className="text-sm font-medium truncate">
                    {displayName}
                    {showOriginal && <span className="text-muted-foreground font-normal"> ({device.original_name})</span>}
                  </div>
                  <div className="text-xs text-muted-foreground truncate">{device.hwid}</div>
                  <div className="text-xs text-muted-foreground">
                    {t.detail_device_added_label} {formatDate(device.added_at, lang)}
                  </div>
                </div>
                <div className="text-right shrink-0">
                  <div className="text-[11px] text-muted-foreground">{t.detail_device_last_request_label}</div>
                  <div className="text-xs font-medium">{formatDateTime(device.last_request_at, lang)}</div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {error && <p className="mt-3 text-xs text-accent-bright">{error}</p>}
    </Card>
  );
}
