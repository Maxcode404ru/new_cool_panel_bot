"use client";

import { useMemo, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { cn } from "@/lib/utils";
import {
  buildEmployeePayload,
  groupPermissions,
  presetForRole,
  samePermissionSet,
  type AdminEmployee,
  type AdminEmployeeCreateInput,
  type AdminEmployeeUpdateInput,
  type CampaignScopeMode,
  type EmployeeRolesCatalog,
} from "@/lib/admin-employees";
import type { AdminCampaign } from "@/lib/api";
import type { Translations } from "@/lib/i18n";

interface EmployeeFormModalProps {
  mode: "create" | "edit";
  employee?: AdminEmployee;
  catalog: EmployeeRolesCatalog;
  campaigns: AdminCampaign[] | null;
  t: Translations["admin_staff"];
  onClose: () => void;
  onSave: (
    payload: AdminEmployeeCreateInput | AdminEmployeeUpdateInput,
    userId: number | null,
  ) => Promise<string | null>;
}

const FIELD_CLASS = "h-10 w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";

export function EmployeeFormModal({
  mode,
  employee,
  catalog,
  campaigns,
  t,
  onClose,
  onSave,
}: EmployeeFormModalProps) {
  const isEditing = mode === "edit";
  const initialRole = employee && catalog.roles.some((preset) => preset.key === employee.role)
    ? employee.role
    : (catalog.roles[0]?.key ?? "");
  const [role, setRole] = useState(initialRole);
  const [selected, setSelected] = useState<string[]>(
    employee?.permissions ?? presetForRole(catalog, initialRole)?.permissions ?? [],
  );
  const [identityType, setIdentityType] = useState<"user_id" | "telegram_id">("telegram_id");
  const [identityValue, setIdentityValue] = useState("");
  const [campaignMode, setCampaignMode] = useState<CampaignScopeMode>(employee?.campaign_ids == null ? "all" : "selected");
  const [campaignIds, setCampaignIds] = useState<number[]>(employee?.campaign_ids ?? []);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const preset = presetForRole(catalog, role);
  const campaignScoped = preset?.campaign_scoped ?? false;
  const selectedSet = new Set(selected);
  const orderedSelected = catalog.permissions.filter((key) => selectedSet.has(key));
  const customized = !samePermissionSet(orderedSelected, preset?.permissions ?? []);
  const groups = useMemo(() => groupPermissions(catalog.permissions), [catalog.permissions]);

  const campaignOptions = useMemo(() => {
    const options = (campaigns ?? []).map((campaign) => ({ id: campaign.id, name: campaign.name }));
    for (const id of campaignIds) {
      if (!options.some((option) => option.id === id)) {
        options.push({ id, name: t.campaign_unknown.replace("{id}", String(id)) });
      }
    }
    return options.sort((left, right) => left.name.localeCompare(right.name));
  }, [campaigns, campaignIds, t.campaign_unknown]);

  function roleLabel(key: string): string {
    return (t.role_names as Record<string, string>)[key] ?? key;
  }
  function categoryLabel(key: string): string {
    return (t.category_names as Record<string, string>)[key] ?? key;
  }
  function permissionLabel(key: string): string {
    return (t.permission_labels as Record<string, string>)[key] ?? key;
  }

  function selectRole(nextRole: string) {
    const nextPreset = presetForRole(catalog, nextRole);
    setRole(nextRole);
    setSelected(nextPreset?.permissions ?? []);
    if (!nextPreset?.campaign_scoped) {
      setCampaignMode("all");
      setCampaignIds([]);
    }
    setError(null);
  }

  function togglePermission(key: string, checked: boolean) {
    if (key === "admin") return;
    setSelected((current) => checked
      ? [...current.filter((item) => item !== key), key]
      : current.filter((item) => item !== key));
    setError(null);
  }

  function toggleCampaign(id: number, checked: boolean) {
    setCampaignIds((current) => checked
      ? [...new Set([...current, id])]
      : current.filter((item) => item !== id));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const result = buildEmployeePayload({
      mode: isEditing ? "edit" : "create",
      userId: identityType === "user_id" ? identityValue : "",
      telegramId: identityType === "telegram_id" ? identityValue : "",
      role,
      presetPermissions: preset?.permissions ?? [],
      selectedPermissions: orderedSelected,
      campaignScoped,
      campaignMode,
      campaignIds,
    });
    if ("error" in result) {
      const messages = t as unknown as Record<string, string>;
      setError(messages[`error_${result.error}`] ?? t.validation_hint);
      return;
    }
    setPending(true);
    setError(null);
    const failure = await onSave(result.payload, isEditing ? employee?.user_id ?? null : null);
    setPending(false);
    if (failure) {
      setError(failure);
      return;
    }
    onClose();
  }

  return (
    <Modal
      onClose={onClose}
      closeLabel={t.cancel_button}
      width="lg"
      dismissible={!pending}
      labelledBy="employee-form-heading"
      panelClassName="max-h-[calc(100vh-2rem)] overflow-y-auto p-4 sm:p-5"
    >
      <h2 id="employee-form-heading" className="pr-10 text-base font-semibold">
        {isEditing ? t.edit_modal_heading : t.create_modal_heading}
      </h2>

      <form onSubmit={(event) => void submit(event)} className="mt-5 space-y-5">
        {!isEditing && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)]">
            <div>
              <label htmlFor="employee-identity-type" className="mb-1.5 block text-xs text-muted-foreground">
                {t.identity_type_label}
              </label>
              <select
                id="employee-identity-type"
                value={identityType}
                onChange={(event) => { setIdentityType(event.target.value as "user_id" | "telegram_id"); setError(null); }}
                disabled={pending}
                className={FIELD_CLASS}
              >
                <option value="telegram_id">{t.identity_telegram}</option>
                <option value="user_id">{t.identity_user}</option>
              </select>
            </div>
            <div>
              <label htmlFor="employee-identity" className="mb-1.5 block text-xs text-muted-foreground">
                {t.identity_value_label}
              </label>
              <input
                id="employee-identity"
                inputMode="numeric"
                value={identityValue}
                onChange={(event) => { setIdentityValue(event.target.value); setError(null); }}
                disabled={pending}
                placeholder={t.identity_placeholder}
                className={FIELD_CLASS}
              />
            </div>
            <p className="text-[11px] text-muted-foreground sm:col-span-2">{t.identity_hint}</p>
          </div>
        )}

        {isEditing && employee && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">{t.identity_label}:</span>
            <span>{employee.username ? `@${employee.username}` : "—"}</span>
            {employee.telegram_id !== null && <span>TG {employee.telegram_id}</span>}
            {employee.user_id !== null && <span>ID {employee.user_id}</span>}
          </div>
        )}

        <div>
          <h3 className="mb-2 text-sm font-semibold">{t.role_presets_heading}</h3>
          <div role="tablist" aria-label={t.role_presets_heading} className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {catalog.roles.map((rolePreset) => (
              <button
                key={rolePreset.key}
                type="button"
                role="tab"
                aria-selected={role === rolePreset.key}
                onClick={() => selectRole(rolePreset.key)}
                disabled={pending}
                className={cn(
                  "rounded-lg border px-3 py-2 text-sm transition-colors active:translate-y-0",
                  role === rolePreset.key
                    ? "border-accent-mid bg-muted text-foreground"
                    : "border-border text-muted-foreground hover:bg-muted",
                )}
              >
                {roleLabel(rolePreset.key)}
              </button>
            ))}
          </div>
        </div>

        <div>
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold">{t.permissions_heading}</h3>
            {customized && <span className="text-[11px] text-amber-500">{t.permissions_hint}</span>}
          </div>
          <div className="space-y-4">
            {groups.map((group) => (
              <fieldset key={group.category}>
                <legend className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  {categoryLabel(group.category)}
                </legend>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {group.permissions.map((key) => (
                    <label
                      key={key}
                      className="flex cursor-pointer items-start gap-2 rounded-lg border border-border bg-background/40 px-3 py-2 text-sm has-[:checked]:border-accent-mid has-[:checked]:bg-accent/10 has-[:disabled]:cursor-default"
                    >
                      <input
                        type="checkbox"
                        checked={key === "admin" || selectedSet.has(key)}
                        disabled={pending || key === "admin"}
                        onChange={(event) => togglePermission(key, event.target.checked)}
                        className="mt-0.5 accent-accent-bright"
                      />
                      <span className="min-w-0">
                        <span className="block">{permissionLabel(key)}</span>
                        <code className="block break-all text-[10px] text-muted-foreground">{key}</code>
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}
          </div>
        </div>

        {campaignScoped && (
          <div className="rounded-lg border border-border bg-background/30 p-3">
            <h3 className="text-sm font-semibold">{t.campaign_scope_heading}</h3>
            <p className="mt-1 text-[11px] text-muted-foreground">{t.campaign_scope_hint}</p>
            <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="campaign-scope"
                  checked={campaignMode === "all"}
                  onChange={() => setCampaignMode("all")}
                  disabled={pending}
                  className="accent-accent-bright"
                />
                {t.campaign_scope_all_option}
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="campaign-scope"
                  checked={campaignMode === "selected"}
                  onChange={() => setCampaignMode("selected")}
                  disabled={pending}
                  className="accent-accent-bright"
                />
                {t.campaign_scope_selected_option}
              </label>
            </div>
            {campaignMode === "selected" && (
              campaigns === null ? (
                <p className="mt-3 text-xs text-amber-500">{t.campaigns_unavailable}</p>
              ) : (
                <>
                  <div className="mt-3 grid max-h-56 grid-cols-1 gap-1.5 overflow-y-auto sm:grid-cols-2">
                    {campaignOptions.length === 0 ? (
                      <p className="text-xs text-muted-foreground">{t.campaign_scope_empty_list}</p>
                    ) : campaignOptions.map((campaign) => (
                      <label key={campaign.id} className="flex items-center gap-2 rounded-md border border-border bg-background/40 px-2.5 py-1.5 text-xs has-[:checked]:border-accent-mid has-[:checked]:bg-accent/10">
                        <input
                          type="checkbox"
                          checked={campaignIds.includes(campaign.id)}
                          onChange={(event) => toggleCampaign(campaign.id, event.target.checked)}
                          disabled={pending}
                          className="accent-accent-bright"
                        />
                        <span className="min-w-0 truncate">{campaign.name}</span>
                      </label>
                    ))}
                  </div>
                  <p className="mt-2 text-[11px] text-muted-foreground">
                    {campaignIds.length === 0
                      ? t.campaign_scope_empty_hint
                      : t.campaigns_selected_count.replace("{count}", String(campaignIds.length))}
                  </p>
                </>
              )
            )}
          </div>
        )}

        {error && <p className="text-sm text-accent-bright" role="alert">{error}</p>}

        <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="secondary" onClick={onClose} disabled={pending}>
            {t.cancel_button}
          </Button>
          <Button type="submit" disabled={pending || !role}>
            {pending ? t.saving : isEditing ? t.save_button : t.create_submit_button}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
