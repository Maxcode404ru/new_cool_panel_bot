"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { ModalPresence } from "@/components/ui/modal-motion";
import { EmployeeFormModal } from "@/components/cabinet/admin/employees/employee-form-modal";
import { useAdminPermission } from "@/components/cabinet/admin/admin-permissions-provider";
import type {
  AdminEmployee,
  AdminEmployeeCreateInput,
  AdminEmployeeUpdateInput,
  EmployeeRolesCatalog,
} from "@/lib/admin-employees";
import { employeeDisplayName, employeeErrorKey } from "@/lib/admin-employees";
import type { AdminCampaign } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { formatDate } from "@/lib/format";

interface EmployeesPanelProps {
  employees: AdminEmployee[] | null;
  catalog: EmployeeRolesCatalog | null;
  campaigns: AdminCampaign[] | null;
  forbidden?: boolean;
  lang: Locale;
  t: Translations["admin_staff"];
}

type EmployeeModalState = { mode: "create" } | { mode: "edit"; employee: AdminEmployee };

function sortEmployees(items: AdminEmployee[]): AdminEmployee[] {
  return [...items].sort((left, right) => {
    if (left.is_owner !== right.is_owner) return left.is_owner ? -1 : 1;
    return (left.user_id ?? 0) - (right.user_id ?? 0);
  });
}

export function EmployeesPanel({ employees, catalog, campaigns, forbidden = false, lang, t }: EmployeesPanelProps) {
  const canManage = useAdminPermission("admin.employees.manage");
  const [items, setItems] = useState<AdminEmployee[]>(sortEmployees(employees ?? []));
  const [modal, setModal] = useState<EmployeeModalState | null>(null);
  const [pending, setPending] = useState<number | "create" | "edit" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  const messages = t as unknown as Record<string, string>;
  function roleLabel(key: string): string {
    return (t.role_names as Record<string, string>)[key] ?? key;
  }
  function permissionLabel(key: string): string {
    return (t.permission_labels as Record<string, string>)[key] ?? key;
  }
  function campaignName(id: number): string {
    return campaigns?.find((campaign) => campaign.id === id)?.name ?? t.campaign_unknown.replace("{id}", String(id));
  }
  function errorMessage(body: unknown, fallback: string): string {
    const detail = body && typeof body === "object" ? (body as { detail?: unknown }).detail : undefined;
    const key = employeeErrorKey(detail);
    return key && typeof messages[key] === "string" ? messages[key] : fallback;
  }

  function toggleExpanded(userId: number | null) {
    if (userId === null) return;
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(userId)) next.delete(userId);
      else next.add(userId);
      return next;
    });
  }

  async function saveEmployee(
    payload: AdminEmployeeCreateInput | AdminEmployeeUpdateInput,
    userId: number | null,
  ): Promise<string | null> {
    setPending(userId === null ? "create" : "edit");
    setError(null);
    try {
      const response = await fetch(userId === null ? "/api/cabinet/admin/employees" : `/api/cabinet/admin/employees/${userId}`, {
        method: userId === null ? "POST" : "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        return errorMessage(body, userId === null ? t.create_error : t.update_error);
      }
      const updated = body as AdminEmployee;
      setItems((current) => sortEmployees(
        current.some((item) => item.user_id === updated.user_id)
          ? current.map((item) => item.user_id === updated.user_id ? updated : item)
          : [...current, updated],
      ));
      return null;
    } catch {
      return t.unavailable_error;
    } finally {
      setPending(null);
    }
  }

  async function removeEmployee(employee: AdminEmployee) {
    if (employee.user_id === null) return;
    if (!window.confirm(t.delete_confirm.replace("{name}", employeeDisplayName(employee)))) return;
    setPending(employee.user_id);
    setError(null);
    try {
      const response = await fetch(`/api/cabinet/admin/employees/${employee.user_id}`, { method: "DELETE" });
      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        setError(errorMessage(body, t.delete_error));
        return;
      }
      setItems((current) => current.filter((item) => item.user_id !== employee.user_id));
    } catch {
      setError(t.unavailable_error);
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="mt-2 max-w-2xl text-sm text-muted-foreground">{t.description}</p>
          </div>
          {canManage && (
            <Button
              type="button"
              size="sm"
              onClick={() => { setError(null); setModal({ mode: "create" }); }}
              disabled={pending !== null || catalog === null}
            >
              {t.add_button}
            </Button>
          )}
        </div>
        {!canManage && <p className="mt-3 text-xs text-muted-foreground">{t.read_only_hint}</p>}
        {catalog === null && <p className="mt-3 text-xs text-amber-500">{t.roles_unavailable}</p>}
        {error && <p className="mt-3 text-sm text-accent-bright" role="alert">{error}</p>}
      </Card>

      {forbidden ? (
        <Card><p className="text-sm text-muted-foreground">{t.forbidden_hint}</p></Card>
      ) : employees === null ? (
        <Card><p className="text-sm text-muted-foreground">{t.list_unavailable}</p></Card>
      ) : items.length === 0 ? (
        <Card><p className="text-sm text-muted-foreground">{t.empty_list}</p></Card>
      ) : (
        <div className="space-y-3">
          {items.map((employee, index) => {
            const isExpanded = employee.user_id !== null && expanded.has(employee.user_id);
            const visiblePermissions = isExpanded ? employee.permissions : employee.permissions.slice(0, 3);
            const hiddenCount = employee.permissions.length - visiblePermissions.length;
            const rowKey = employee.user_id ?? `owner-${index}`;
            return (
              <Card key={rowKey} padding="md" className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="min-w-0 truncate text-sm font-semibold">{employeeDisplayName(employee)}</h2>
                    <Badge variant={employee.is_owner ? "accent" : "default"}>{roleLabel(employee.role)}</Badge>
                    {employee.username && <span className="text-xs text-muted-foreground">@{employee.username}</span>}
                    {employee.telegram_id !== null && <span className="text-xs text-muted-foreground">TG {employee.telegram_id}</span>}
                    {employee.user_id !== null && <span className="text-xs text-muted-foreground">ID {employee.user_id}</span>}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                    <span className="font-medium text-foreground">{t.permissions_label}:</span>
                    {employee.is_owner ? (
                      <span>{t.permissions_all}</span>
                    ) : employee.permissions.length === 0 ? (
                      <span>—</span>
                    ) : (
                      <>
                        {visiblePermissions.map((key) => (
                          <span key={key} title={key} className="rounded border border-border bg-background/40 px-1.5 py-0.5 text-[11px]">
                            {permissionLabel(key)}
                          </span>
                        ))}
                        {(hiddenCount > 0 || isExpanded) && (
                          <button
                            type="button"
                            onClick={() => toggleExpanded(employee.user_id)}
                            className="rounded px-1.5 py-0.5 text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                          >
                            {isExpanded ? t.hide_permissions : `+${hiddenCount}`}
                          </button>
                        )}
                      </>
                    )}
                  </div>

                  {employee.role === "partner" && (
                    <p className="text-xs text-muted-foreground">
                      <span className="font-medium text-foreground">{t.campaign_scope_label}:</span>{" "}
                      {employee.campaign_ids === null
                        ? t.campaign_scope_all
                        : employee.campaign_ids.length === 0
                          ? t.campaign_scope_none
                          : t.campaign_scope_selected.replace("{names}", employee.campaign_ids.map(campaignName).join(", "))}
                    </p>
                  )}

                  {employee.created_at && (
                    <p className="text-[11px] text-muted-foreground">
                      {t.created_label.replace("{date}", formatDate(employee.created_at, lang))}
                    </p>
                  )}
                </div>

                {canManage && !employee.is_owner && (
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      size="xs"
                      onClick={() => { setError(null); setModal({ mode: "edit", employee }); }}
                      disabled={pending !== null || catalog === null}
                    >
                      {t.edit_button}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      className="hover:text-accent-bright"
                      onClick={() => void removeEmployee(employee)}
                      disabled={pending !== null}
                    >
                      {pending === employee.user_id ? t.deleting : t.delete_button}
                    </Button>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}

      <ModalPresence>
        {modal && catalog && (
          <EmployeeFormModal
            key={modal.mode === "edit" ? `edit-${modal.employee.user_id}` : "create"}
            mode={modal.mode}
            employee={modal.mode === "edit" ? modal.employee : undefined}
            catalog={catalog}
            campaigns={campaigns}
            t={t}
            onClose={() => setModal(null)}
            onSave={saveEmployee}
          />
        )}
      </ModalPresence>
    </div>
  );
}
