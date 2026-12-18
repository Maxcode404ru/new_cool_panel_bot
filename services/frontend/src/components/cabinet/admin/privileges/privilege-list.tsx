"use client";

import { useState } from "react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import type { Translations } from "@/lib/i18n";
import type { AdminPrivilege } from "@/lib/api";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface PrivilegeListProps {
  privileges: AdminPrivilege[] | null;
  t: Translations["admin_privileges"];
}

export function PrivilegeList({ privileges, t }: PrivilegeListProps) {
  const [items, setItems] = useState(privileges ?? []);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(privilege: AdminPrivilege) {
    if (!window.confirm(t.delete_confirm)) return;
    setPending(privilege.id);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/privileges/${privilege.id}`, { method: "DELETE" });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error ?? "delete failed");
      }
      setItems((prev) => prev.filter((p) => p.id !== privilege.id));
    } catch (err) {
      setError(err instanceof Error && err.message === "Privilege has users assigned — reassign them first" ? t.delete_error_has_users : err instanceof Error && err.message === "Cannot delete the default privilege" ? t.delete_error_default : t.action_error);
    } finally {
      setPending(null);
    }
  }

  if (privileges === null) {
    return <p className="text-sm text-muted-foreground">{t.list_unavailable}</p>;
  }
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.empty_list}</p>;
  }

  return (
    <div className="space-y-2">
      {error && <p className="text-sm text-accent-bright">{error}</p>}
      {items.map((privilege) => (
        <div key={privilege.id} className="bg-muted/90 border border-border rounded-lg p-4">
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <div className="min-w-0">
              <div className="flex items-center gap-2 mb-1 flex-wrap">
                <span className="text-xs text-muted-foreground">#{privilege.id}</span>
                {privilege.is_default && <Badge variant="default">{t.default_badge}</Badge>}
              </div>
              <div className="text-sm font-semibold truncate">{privilege.name}</div>
              <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                {privilege.is_default && <span>{t.default_hint}</span>}
                {privilege.auto_assign_min_topup && (
                  <span>{t.auto_assign_hint.replace("{amount}", parseFloat(privilege.auto_assign_min_topup).toFixed(2))}</span>
                )}
                <span>{t.users_count_label.replace("{count}", String(privilege.user_count))}</span>
                {privilege.plan_discounts.length > 0 && (
                  <span>{t.discounts_count_label.replace("{count}", String(privilege.plan_discounts.length))}</span>
                )}
              </div>
            </div>
            <Can permission="admin.marketing.privileges.manage">
              <div className="flex items-center gap-1 shrink-0">
                <Link
                  href={`/admin/marketing/privileges/${privilege.id}/edit`}
                  className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
                  aria-label={t.edit_button}
                >
                  {t.edit_button}
                </Link>
                <button
                  type="button"
                  onClick={() => remove(privilege)}
                  disabled={pending === privilege.id}
                  aria-label={t.delete_button}
                  className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
                >
                  {t.delete_button}
                </button>
              </div>
            </Can>
          </div>
        </div>
      ))}
    </div>
  );
}
