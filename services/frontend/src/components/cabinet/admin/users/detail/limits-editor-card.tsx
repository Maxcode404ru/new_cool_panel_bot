"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import type { Translations } from "@/lib/i18n";
import type { AdminLimitMode } from "@/lib/api";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface LimitsEditorCardProps {
  userId: number;
  t: Translations["admin_users"];
}

type EditorKey = "traffic" | "devices" | null;

const MODES: AdminLimitMode[] = ["add", "deduct", "set"];

export function LimitsEditorCard({ userId, t }: LimitsEditorCardProps) {
  const router = useRouter();
  const [open, setOpen] = useState<EditorKey>(null);
  const [mode, setMode] = useState<AdminLimitMode>("add");
  const [value, setValue] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const modeLabel: Record<AdminLimitMode, string> = {
    add: t.detail_limit_mode_add,
    deduct: t.detail_limit_mode_deduct,
    set: t.detail_limit_mode_set,
  };

  function toggle(key: EditorKey) {
    setError(null);
    setValue("");
    setMode("add");
    setOpen((prev) => (prev === key ? null : key));
  }

  async function submit(permanent: boolean) {
    const num = Number(value);
    if (!Number.isFinite(num) || num <= 0) return;
    setPending(true);
    setError(null);
    try {
      const path =
        open === "traffic"
          ? `/api/cabinet/admin/users/${userId}/subscription/traffic-limit`
          : `/api/cabinet/admin/users/${userId}/subscription/device-limit`;
      const body =
        open === "traffic"
          ? { mode, value_bytes: Math.round(num * 1024 ** 3), permanent }
          : { mode, value: Math.round(num), permanent };
      const res = await fetch(path, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error("update failed");
      setOpen(null);
      router.refresh();
    } catch {
      setError(t.detail_action_error);
    } finally {
      setPending(false);
    }
  }

  const btnClass = buttonVariants({ variant: "secondary", size: "sm" });

  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.detail_limits_heading}</h2>

      <div className="flex flex-wrap gap-3 mb-3">
        <Can permission="admin.database.manage">
          <button type="button" onClick={() => toggle("traffic")} disabled={pending} className={btnClass}>
            {t.detail_edit_traffic_button}
          </button>
          <button type="button" onClick={() => toggle("devices")} disabled={pending} className={btnClass}>
            {t.detail_edit_devices_button}
          </button>
        </Can>
      </div>

      <MenuPresence>
        {open !== null && (
          <MenuReveal className="bg-background/40 border border-border rounded-lg p-4 space-y-3">
          <div className="flex gap-1.5">
            {MODES.map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`px-2.5 py-1 rounded-md text-xs border transition-colors ${
                  mode === m ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
                }`}
              >
                {modeLabel[m]}
              </button>
            ))}
          </div>

          <div>
            <label className="text-xs text-muted-foreground block mb-1.5">
              {open === "traffic" ? t.detail_traffic_value_label : t.detail_devices_value_label}
            </label>
            <input
              type="number"
              min={0}
              value={value}
              onChange={(e) => setValue(e.target.value)}
              className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
            />
          </div>

          <div className="flex flex-wrap gap-3">
            <button type="button" onClick={() => submit(false)} disabled={pending} className={btnClass}>
              {t.detail_save_button}
            </button>
            <button
              type="button"
              onClick={() => submit(true)}
              disabled={pending}
              className={buttonVariants({ variant: "primary", size: "sm" })}
            >
              {t.detail_save_permanent_button}
            </button>
          </div>
          </MenuReveal>
        )}
      </MenuPresence>

      {error && <p className="mt-3 text-xs text-accent-bright">{error}</p>}
    </Card>
  );
}
