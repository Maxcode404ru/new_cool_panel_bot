"use client";

import { useState } from "react";
import type { Translations } from "@/lib/i18n";
import { Modal } from "@/components/ui/modal";

interface BanUserModalProps {
  t: Translations["admin_users"];
  onClose: () => void;
  onSubmit: (reason: string, until: string) => void | Promise<void>;
  submitting: boolean;
}

export function BanUserModal({ t, onClose, onSubmit, submitting }: BanUserModalProps) {
  const [reason, setReason] = useState("");
  const [until, setUntil] = useState("");

  return (
    <Modal onClose={onClose} closeLabel={t.detail_ban_cancel_button} dismissible={!submitting}>
    <h2 className="text-base font-semibold mb-4">{t.detail_ban_modal_heading}</h2>

    <label className="text-xs text-muted-foreground block mb-1.5">{t.detail_ban_reason_label}</label>
    <input
      type="text"
      value={reason}
      onChange={(e) => setReason(e.target.value)}
      placeholder={t.detail_ban_reason_placeholder}
      maxLength={255}
      disabled={submitting}
      className="w-full mb-4 rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-accent"
    />

    <label className="text-xs text-muted-foreground block mb-1.5">{t.detail_ban_until_label}</label>
    <input
      type="datetime-local"
      value={until}
      onChange={(e) => setUntil(e.target.value)}
      disabled={submitting}
      className="w-full mb-1.5 rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-accent"
    />
    <p className="text-xs text-muted-foreground mb-5">{t.detail_ban_until_hint}</p>

    <div className="flex gap-2">
      <button
        type="button"
        onClick={onClose}
        disabled={submitting}
        className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-background/50 transition-colors disabled:opacity-50"
      >
        {t.detail_ban_cancel_button}
      </button>
      <button
        type="button"
        onClick={() => onSubmit(reason.trim(), until ? new Date(until).toISOString() : "")}
        disabled={submitting}
        className="flex-1 rounded-lg bg-gradient-accent text-white px-4 py-2 text-sm font-medium hover:opacity-90 transition-opacity disabled:opacity-50"
      >
        {t.detail_ban_submit_button}
      </button>
    </div>
    </Modal>
  );
}
