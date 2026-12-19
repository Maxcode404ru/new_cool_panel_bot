"use client";

import { useState } from "react";
import type { Translations } from "@/lib/i18n";
import type { MigrationExistingUserAction, MigrationItemOut, MigrationSessionOut } from "@/lib/api";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import { Card } from "@/components/ui/card";

interface ExistingUsersPanelProps {
  sessionId: number;
  defaultAction: MigrationExistingUserAction;
  overrides: Record<string, MigrationExistingUserAction>;
  onSessionUpdate: (session: MigrationSessionOut) => void;
  t: Translations["admin_migration"];
}

const FETCH_LIMIT = 500;
const ACTION_OPTIONS: MigrationExistingUserAction[] = ["sync", "create", "skip"];
const ACTION_LABEL_KEYS: Record<MigrationExistingUserAction, keyof Translations["admin_migration"]> = {
  sync: "existing_action_sync",
  create: "existing_action_create",
  skip: "existing_action_skip",
};

export function ExistingUsersPanel({ sessionId, defaultAction, overrides, onSessionUpdate, t }: ExistingUsersPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [items, setItems] = useState<MigrationItemOut[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [localOverrides, setLocalOverrides] = useState(overrides);
  const [saving, setSaving] = useState<number | null>(null);

  async function toggle() {
    const next = !expanded;
    setExpanded(next);
    if (next && items === null) {
      setLoading(true);
      try {
        const res = await fetch(
          `/api/cabinet/admin/migrations/bedolaga/${sessionId}/items?status_filter=pending&limit=${FETCH_LIMIT}`
        );
        if (res.ok) {
          const all: MigrationItemOut[] = await res.json();
          setItems(all.filter((item) => item.target_user_id !== null));
        }
      } finally {
        setLoading(false);
      }
    }
  }

  async function setOverride(sourceUserId: number, action: MigrationExistingUserAction) {
    setSaving(sourceUserId);
    const next = { ...localOverrides, [String(sourceUserId)]: action };
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${sessionId}/config`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ existing_user_overrides: next }),
      });
      if (res.ok) {
        setLocalOverrides(next);
        onSessionUpdate(await res.json());
      }
    } finally {
      setSaving(null);
    }
  }

  return (
    <Card padding="md">
      <button type="button" onClick={toggle} className="w-full flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold">{t.existing_users_heading}</h2>
      </button>
      <p className="text-xs text-muted-foreground mt-1">{t.existing_users_description}</p>

      <MenuPresence>
        {expanded && (
          <MenuReveal className="mt-4 space-y-1.5 max-h-96 overflow-y-auto">
            {loading && <p className="text-xs text-muted-foreground">{t.loading}</p>}
            {items?.length === FETCH_LIMIT && (
              <p className="text-xs text-muted-foreground/70 mb-2">
                {t.existing_users_truncated_notice.replace("{limit}", String(FETCH_LIMIT))}
              </p>
            )}
            {items?.map((item) => {
              const current = localOverrides[String(item.source_user_id)] ?? defaultAction;
              return (
                <div
                  key={item.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-border bg-background/40 px-3 py-2"
                >
                  <span className="text-xs">
                    {t.conflicts_source_user_prefix} {item.source_user_id} → #{item.target_user_id}
                  </span>
                  <select
                    value={current}
                    onChange={(e) => setOverride(item.source_user_id, e.target.value as MigrationExistingUserAction)}
                    disabled={saving === item.source_user_id}
                    className="bg-background/60 border border-border rounded-md px-2 py-1 text-xs focus:outline-hidden focus:border-accent-mid"
                  >
                    {ACTION_OPTIONS.map((action) => (
                      <option key={action} value={action}>
                        {t[ACTION_LABEL_KEYS[action]]}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
            {items?.length === 0 && <p className="text-xs text-muted-foreground">{t.existing_users_empty}</p>}
          </MenuReveal>
        )}
      </MenuPresence>
    </Card>
  );
}
