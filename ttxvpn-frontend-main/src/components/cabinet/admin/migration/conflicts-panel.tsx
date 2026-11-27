"use client";

import { useState } from "react";
import { migrationErrorLabel, migrationWarningLabel } from "@/lib/migration-labels";
import {
  buildConflictResolutionInput,
  visibleConflictActions,
  InvalidConflictActionError,
} from "@/lib/migration-conflict-resolution";
import type { Translations } from "@/lib/i18n";
import type { MigrationConflictActionName, MigrationItemOut, MigrationSessionOut } from "@/lib/api";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";

interface ConflictsPanelProps {
  sessionId: number;
  conflictCount: number;
  onSessionUpdate: (session: MigrationSessionOut) => void;
  t: Translations["admin_migration"];
}

const CONFLICT_ERROR_LABEL_KEYS: Record<string, keyof Translations["admin_migration"]> = {
  item_not_found: "conflicts_error_item_not_found",
  item_not_conflict: "conflicts_error_item_not_conflict",
  conflict_code_mismatch: "conflicts_error_conflict_code_mismatch",
  unsupported_conflict_action: "conflicts_error_unsupported_conflict_action",
  user_id_not_a_candidate: "conflicts_error_user_id_not_a_candidate",
  target_user_not_found: "conflicts_error_target_user_not_found",
};

function conflictErrorLabel(t: Translations["admin_migration"], code: string): string {
  const key = CONFLICT_ERROR_LABEL_KEYS[code];
  return key ? t[key] : t.conflicts_error_generic;
}

function resolvedActionLabel(t: Translations["admin_migration"], item: MigrationItemOut): string {
  const resolution = item.conflict_resolution;
  if (!resolution) return "";
  if (resolution.action === "sync_except_device_limit") return t.conflicts_resolved_sync_except_device_limit_label;
  if (resolution.action === "select_target") {
    return t.conflicts_resolved_select_target_label.replace("{id}", String(resolution.user_id ?? ""));
  }
  return t.conflicts_resolved_skip_label;
}

export function ConflictsPanel({ sessionId, conflictCount, onSessionUpdate, t }: ConflictsPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [items, setItems] = useState<MigrationItemOut[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [resolvingItemId, setResolvingItemId] = useState<number | null>(null);
  const [expandedActionItemId, setExpandedActionItemId] = useState<number | null>(null);
  const [selectedCandidateByItem, setSelectedCandidateByItem] = useState<Record<number, number>>({});
  const [errorByItem, setErrorByItem] = useState<Record<number, string>>({});

  async function loadItems() {
    setLoading(true);
    try {
      const res = await fetch(
        `/api/cabinet/admin/migrations/bedolaga/${sessionId}/items?status_filter=conflict&limit=500`
      );
      if (res.ok) setItems(await res.json());
    } finally {
      setLoading(false);
    }
  }

  async function toggle() {
    const next = !expanded;
    setExpanded(next);
    if (next && items === null) await loadItems();
  }

  async function refreshSession() {
    const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${sessionId}`);
    if (res.ok) onSessionUpdate(await res.json());
  }

  async function resolve(item: MigrationItemOut, action: MigrationConflictActionName, userId?: number) {
    let body;
    try {
      body = buildConflictResolutionInput(item, action, userId);
    } catch (err) {
      if (err instanceof InvalidConflictActionError) return;
      throw err;
    }

    setResolvingItemId(item.id);
    setErrorByItem((prev) => {
      const next = { ...prev };
      delete next[item.id];
      return next;
    });
    try {
      const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${sessionId}/items/${item.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conflict_resolution: body }),
      });
      if (res.ok) {
        setItems((prev) => (prev ? prev.filter((i) => i.id !== item.id) : prev));
        setExpandedActionItemId(null);
        await refreshSession();
        return;
      }
      const data = await res.json().catch(() => null);
      const code = data && typeof data.error === "string" ? data.error : "generic";
      setErrorByItem((prev) => ({ ...prev, [item.id]: conflictErrorLabel(t, code) }));
      await Promise.all([loadItems(), refreshSession()]);
    } catch {
      setErrorByItem((prev) => ({ ...prev, [item.id]: t.conflicts_error_generic }));
    } finally {
      setResolvingItemId(null);
    }
  }

  return (
    <div className="bg-muted/90 border border-amber-500/30 rounded-xl p-5">
      <button type="button" onClick={toggle} className="w-full flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold text-amber-500">
          {t.conflicts_heading.replace("{count}", String(conflictCount))}
        </h2>
      </button>
      <p className="text-xs text-muted-foreground mt-1">{t.conflicts_description}</p>

      <MenuPresence>
        {expanded && (
          <MenuReveal className="mt-4 space-y-2">
          {loading && <p className="text-xs text-muted-foreground">{t.loading}</p>}
          {items?.map((item) => {
            const actions = visibleConflictActions(item);
            const resolving = resolvingItemId === item.id;
            const error = errorByItem[item.id];
            const isExpandedForActions = expandedActionItemId === item.id;
            const selectedCandidate = selectedCandidateByItem[item.id];

            return (
              <div
                key={item.id}
                className="rounded-lg border border-border bg-background/40 px-3 py-2.5 space-y-2"
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-medium">
                      {t.conflicts_source_user_prefix} {item.source_user_id}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {migrationErrorLabel(t, item.error_code ?? "unknown")}
                    </div>
                    {item.warning_codes.length > 0 && (
                      <div className="text-xs text-muted-foreground/70">
                        {item.warning_codes.map((w) => migrationWarningLabel(t, w)).join(", ")}
                      </div>
                    )}
                  </div>

                  {item.conflict_resolution ? (
                    <span className="shrink-0 text-xs px-3 py-1.5 rounded-md border border-border text-muted-foreground">
                      {resolvedActionLabel(t, item)}
                    </span>
                  ) : (
                    <div className="shrink-0 flex flex-wrap items-center gap-2 justify-end">
                      {actions.includes("skip") && (
                        <button
                          type="button"
                          onClick={() => resolve(item, "skip")}
                          disabled={resolving}
                          className="text-xs px-3 py-1.5 rounded-md border border-border hover:bg-muted transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                          {resolving ? t.conflicts_resolving : t.conflicts_skip_button}
                        </button>
                      )}
                      {actions.includes("sync_except_device_limit") && (
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedActionItemId(isExpandedForActions ? null : item.id)
                          }
                          disabled={resolving}
                          className="text-xs px-3 py-1.5 rounded-md border border-accent/40 text-accent-bright hover:bg-accent/10 transition-colors disabled:opacity-50"
                        >
                          {t.conflicts_sync_except_device_limit_button}
                        </button>
                      )}
                      {actions.includes("select_target") && (
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedActionItemId(isExpandedForActions ? null : item.id)
                          }
                          disabled={resolving}
                          className="text-xs px-3 py-1.5 rounded-md border border-accent/40 text-accent-bright hover:bg-accent/10 transition-colors disabled:opacity-50"
                        >
                          {t.conflicts_select_target_button}
                        </button>
                      )}
                    </div>
                  )}
                </div>

                {error && <p className="text-xs text-accent-bright">{error}</p>}

                <MenuPresence>
                  {isExpandedForActions && actions.includes("sync_except_device_limit") && (
                    <MenuReveal className="rounded-lg border border-accent/30 bg-accent/5 p-3 space-y-2">
                    <p className="text-xs text-muted-foreground">
                      {t.conflicts_sync_except_device_limit_description}
                    </p>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => resolve(item, "sync_except_device_limit")}
                        disabled={resolving}
                        className="text-xs px-3 py-1.5 rounded-md bg-gradient-accent text-white disabled:opacity-50"
                      >
                        {resolving ? t.conflicts_resolving : t.conflicts_sync_except_device_limit_confirm}
                      </button>
                      <button
                        type="button"
                        onClick={() => setExpandedActionItemId(null)}
                        disabled={resolving}
                        className="text-xs px-3 py-1.5 rounded-md border border-border hover:bg-muted disabled:opacity-50"
                      >
                        {t.conflicts_select_target_cancel}
                      </button>
                    </div>
                    </MenuReveal>
                  )}
                </MenuPresence>

                <MenuPresence>
                  {isExpandedForActions && actions.includes("select_target") && (
                    <MenuReveal className="rounded-lg border border-accent/30 bg-accent/5 p-3 space-y-2">
                    <p className="text-xs text-muted-foreground">{t.conflicts_select_target_description}</p>
                    <div className="flex flex-wrap gap-2">
                      {(item.conflicting_target_user_ids ?? []).map((candidateId) => (
                        <button
                          key={candidateId}
                          type="button"
                          onClick={() =>
                            setSelectedCandidateByItem((prev) => ({ ...prev, [item.id]: candidateId }))
                          }
                          disabled={resolving}
                          className={`text-xs px-3 py-1.5 rounded-md border transition-colors disabled:opacity-50 ${
                            selectedCandidate === candidateId
                              ? "bg-accent/20 border-accent/40 text-accent-bright"
                              : "border-border hover:bg-muted"
                          }`}
                        >
                          {t.conflicts_select_target_candidate_prefix} {candidateId}
                        </button>
                      ))}
                    </div>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => selectedCandidate !== undefined && resolve(item, "select_target", selectedCandidate)}
                        disabled={resolving || selectedCandidate === undefined}
                        className="text-xs px-3 py-1.5 rounded-md bg-gradient-accent text-white disabled:opacity-50"
                      >
                        {resolving ? t.conflicts_resolving : t.conflicts_select_target_confirm}
                      </button>
                      <button
                        type="button"
                        onClick={() => setExpandedActionItemId(null)}
                        disabled={resolving}
                        className="text-xs px-3 py-1.5 rounded-md border border-border hover:bg-muted disabled:opacity-50"
                      >
                        {t.conflicts_select_target_cancel}
                      </button>
                    </div>
                    </MenuReveal>
                  )}
                </MenuPresence>
              </div>
            );
          })}
          {items?.length === 0 && <p className="text-xs text-muted-foreground">{t.conflicts_empty}</p>}
          </MenuReveal>
        )}
      </MenuPresence>
    </div>
  );
}
