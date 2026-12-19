"use client";

import { useState } from "react";
import { ProviderIcon } from "@/components/ui/provider-icon";
import type { Translations } from "@/lib/i18n";
import { Modal } from "@/components/ui/modal";
import { buttonVariants } from "@/components/ui/button-variants";
import { mergeConfirmErrorKey } from "@/lib/merge-confirm-error";

interface MergeConfirmModalProps {
  provider: string;
  t: Translations["profile"];
  onDone: () => void;
  onCancel: () => void;
}

export function MergeConfirmModal({ provider, t, onDone, onCancel }: MergeConfirmModalProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/cabinet/integrations/merge/confirm", { method: "POST" });
      if (!res.ok) {
        const body = await res.json().catch(() => null) as { error?: unknown } | null;
        setError(t[mergeConfirmErrorKey(res.status, body?.error)]);
        setBusy(false);
        return;
      }
      onDone();
    } catch {
      setError(t.merge_error);
      setBusy(false);
    }
  }

  async function cancel() {
    setBusy(true);
    try {
      await fetch("/api/cabinet/integrations/merge/cancel", { method: "POST" });
    } finally {
      onCancel();
    }
  }

  return (
    <Modal onClose={cancel} closeLabel={t.merge_cancel_button} dismissible={!busy}>
    <div className="flex items-center gap-2 mb-3">
      <ProviderIcon provider={provider} size={22} />
      <h2 className="text-base font-semibold">{t.merge_heading}</h2>
    </div>
    <p className="text-sm text-muted-foreground leading-relaxed mb-5">{t.merge_description}</p>

    {error && <p className="text-xs text-accent-bright mb-3">{error}</p>}

    <div className="flex gap-2">
      <button
        type="button"
        onClick={cancel}
        disabled={busy}
        className={buttonVariants({ variant: "secondary", size: "md", className: "flex-1" })}
      >
        {t.merge_cancel_button}
      </button>
      <button
        type="button"
        onClick={confirm}
        disabled={busy}
        className={buttonVariants({ variant: "primary", size: "md", className: "flex-1" })}
      >
        {busy ? t.merge_confirming : t.merge_confirm_button}
      </button>
    </div>
    </Modal>
  );
}
