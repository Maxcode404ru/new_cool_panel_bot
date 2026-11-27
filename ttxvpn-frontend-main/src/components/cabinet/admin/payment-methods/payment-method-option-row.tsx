"use client";

import { useState } from "react";
import { Switch } from "@/components/ui/switch";
import type { Translations } from "@/lib/i18n";
import type { AdminPaymentMethodOption } from "@/lib/api";

interface PaymentMethodOptionRowProps {
  methodId: number;
  option: AdminPaymentMethodOption;
  t: Translations["admin_payment_methods"];
  onUpdate: (result: AdminPaymentMethodOption) => void;
}

async function patchOption(
  methodId: number,
  optionId: number,
  body: Record<string, unknown>
): Promise<{ ok: true; data: AdminPaymentMethodOption } | { ok: false }> {
  const res = await fetch(`/api/cabinet/admin/payment-methods/${methodId}/options/${optionId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) return { ok: false };
  return { ok: true, data: await res.json() };
}

export function PaymentMethodOptionRow({ methodId, option, t, onUpdate }: PaymentMethodOptionRowProps) {
  const [minAmount, setMinAmount] = useState(String(option.min_amount_rub));
  const [markup, setMarkup] = useState(option.markup_percent);
  const [displayName, setDisplayName] = useState(option.display_name);
  const [saving, setSaving] = useState(false);
  const [togglePending, setTogglePending] = useState(false);
  const [error, setError] = useState(false);
  const [saved, setSaved] = useState(false);

  const dirty =
    minAmount !== String(option.min_amount_rub) || markup !== option.markup_percent || displayName !== option.display_name;

  async function handleToggle(next: boolean) {
    setTogglePending(true);
    const result = await patchOption(methodId, option.id, { enabled: next });
    setTogglePending(false);
    if (result.ok) onUpdate(result.data);
  }

  async function handleSave() {
    setSaving(true);
    setError(false);
    setSaved(false);
    const result = await patchOption(methodId, option.id, {
      min_amount_rub: Number(minAmount),
      markup_percent: Number(markup),
      display_name: displayName,
    });
    setSaving(false);
    if (result.ok) {
      onUpdate(result.data);
      setSaved(true);
      return;
    }
    setError(true);
  }

  return (
    <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto_auto_auto_auto] items-center gap-2 rounded-lg border border-border bg-background/40 px-3 py-2">
      <input
        type="text"
        value={displayName}
        onChange={(e) => setDisplayName(e.target.value)}
        className="bg-transparent text-xs font-medium focus:outline-hidden focus:border-b focus:border-accent-mid min-w-0"
      />
      <div className="flex items-center gap-1">
        <label className="text-[10px] text-muted-foreground">{t.option_min_amount_label}</label>
        <input
          type="number"
          value={minAmount}
          onChange={(e) => setMinAmount(e.target.value)}
          className="w-16 bg-background/60 border border-border rounded-md px-1.5 py-1 text-xs focus:outline-hidden focus:border-accent-mid"
        />
      </div>
      <div className="flex items-center gap-1">
        <label className="text-[10px] text-muted-foreground">{t.option_markup_label}</label>
        <input
          type="number"
          value={markup}
          onChange={(e) => setMarkup(e.target.value)}
          className="w-16 bg-background/60 border border-border rounded-md px-1.5 py-1 text-xs focus:outline-hidden focus:border-accent-mid"
        />
      </div>
      <button
        type="button"
        onClick={handleSave}
        disabled={saving || !dirty}
        className="text-xs px-2.5 py-1 rounded-md border border-border hover:bg-muted transition-colors disabled:opacity-40 disabled:hover:bg-transparent"
      >
        {saving ? t.saving : saved ? t.saved_notice : t.save_button}
      </button>
      <Switch checked={option.enabled} onCheckedChange={handleToggle} disabled={togglePending} ariaLabel={option.display_name} />
      {error && <p className="col-span-full text-[10px] text-accent-bright">{t.update_error}</p>}
    </div>
  );
}
