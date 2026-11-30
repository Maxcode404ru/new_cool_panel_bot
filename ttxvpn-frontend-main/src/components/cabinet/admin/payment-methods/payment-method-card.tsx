"use client";

import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { Badge } from "@/components/ui/badge";
import { PaymentMethodOptionRow } from "@/components/cabinet/admin/payment-methods/payment-method-option-row";
import { ModalPresence } from "@/components/ui/modal-motion";
import { Modal } from "@/components/ui/modal";
import { ConfirmModal } from "@/components/ui/confirm-modal";
import type { Translations } from "@/lib/i18n";
import type { AdminPaymentMethod, AdminPaymentMethodOption, AdminPaymentMethodProvider, PaymentMethodScope } from "@/lib/api";
import { paymentMethodDefinition } from "@/lib/payment-method-catalog";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { buttonVariants } from "@/components/ui/button-variants";

interface PaymentMethodCardProps {
  method: AdminPaymentMethod;
  position: number;
  totalMethods: number;
  t: Translations["admin_payment_methods"];
  onUpdate: (result: AdminPaymentMethod) => void;
  onMoveToPosition: (position: number) => void;
  orderDisabled: boolean;
  onDelete: (id: number) => Promise<boolean>;
  deletePending: boolean;
  deleteDisabled: boolean;
}

const PROVIDER_LABEL_KEYS: Record<AdminPaymentMethodProvider, "provider_heleket" | "provider_platega" | "provider_moxin" | "provider_2328pay" | "provider_cispay" | "provider_rollypay" | "provider_stars"> = {
  heleket: "provider_heleket",
  platega: "provider_platega",
  moxin: "provider_moxin",
  "2328pay": "provider_2328pay",
  cispay: "provider_cispay",
  rollypay: "provider_rollypay",
  stars: "provider_stars",
};

const SCOPES: PaymentMethodScope[] = ["site", "bot", "both"];
const SCOPE_LABEL_KEYS: Record<PaymentMethodScope, "scope_site" | "scope_bot" | "scope_both"> = {
  site: "scope_site",
  bot: "scope_bot",
  both: "scope_both",
};
const SETTINGS_FIELD_CLASS_NAME =
  "h-10 w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";

async function patchMethod(
  id: number,
  body: Record<string, unknown>,
): Promise<{ ok: true; data: AdminPaymentMethod } | { ok: false; status: number; detail?: unknown }> {
  try {
    const res = await fetch(`/api/cabinet/admin/payment-methods/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) return { ok: false, status: res.status, detail: data?.detail ?? data?.error };
    return { ok: true, data: data as AdminPaymentMethod };
  } catch {
    return { ok: false, status: 503 };
  }
}

function updateErrorMessage(
  result: { status: number; detail?: unknown },
  t: Translations["admin_payment_methods"],
): string {
  return resolveAdminSettingsError(result.status, result.detail, {
    fallback: t.update_error,
    validation: t.validation_error,
    notFound: t.not_found_error,
    conflict: t.conflict_error,
    unavailable: t.unavailable_error,
  });
}

export function PaymentMethodCard({
  method,
  position,
  totalMethods,
  t,
  onUpdate,
  onMoveToPosition,
  orderDisabled,
  onDelete,
  deletePending,
  deleteDisabled,
}: PaymentMethodCardProps) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [provider, setProvider] = useState(method.provider);
  const [scope, setScope] = useState(method.scope);
  const [priorityInput, setPriorityInput] = useState(String(position));
  const [minAmount, setMinAmount] = useState(String(method.min_amount_rub));
  const [markup, setMarkup] = useState(method.markup_percent);
  const [nameRu, setNameRu] = useState(method.display_name_ru);
  const [nameEn, setNameEn] = useState(method.display_name_en);
  const [saving, setSaving] = useState(false);
  const [togglePending, setTogglePending] = useState(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setPriorityInput(String(position));
  }, [position]);

  const dirty =
    provider !== method.provider ||
    scope !== method.scope ||
    minAmount !== String(method.min_amount_rub) ||
    markup !== method.markup_percent ||
    nameRu !== method.display_name_ru ||
    nameEn !== method.display_name_en;

  const definition = paymentMethodDefinition(method.method_key);
  const providers = definition?.providers.includes(method.provider)
    ? definition.providers
    : [method.provider, ...(definition?.providers ?? [])];

  async function handleToggle(next: boolean) {
    setTogglePending(true);
    setError(null);
    const result = await patchMethod(method.id, { enabled: next });
    setTogglePending(false);
    if (result.ok) onUpdate(result.data);
    else setError(updateErrorMessage(result, t));
  }

  async function handleSave() {
    const min = Number(minAmount);
    const markupValue = Number(markup);
    if (!Number.isFinite(min) || min < 0 || !Number.isFinite(markupValue) || markupValue < 0) {
      setError(t.validation_error);
      return;
    }
    setSaving(true);
    setError(null);
    setSaved(false);
    const result = await patchMethod(method.id, {
      provider,
      scope,
      min_amount_rub: Math.round(min),
      markup_percent: markupValue,
      display_name_ru: nameRu,
      display_name_en: nameEn,
    });
    setSaving(false);
    if (result.ok) {
      onUpdate(result.data);
      setProvider(result.data.provider);
      setScope(result.data.scope);
      setMinAmount(String(result.data.min_amount_rub));
      setMarkup(result.data.markup_percent);
      setNameRu(result.data.display_name_ru);
      setNameEn(result.data.display_name_en);
      if (result.data.provider !== provider) {
        setError(t.provider_update_error);
        return;
      }
      setSaved(true);
      return;
    }
    setError(updateErrorMessage(result, t));
  }

  function openSettings() {
    setProvider(method.provider);
    setScope(method.scope);
    setMinAmount(String(method.min_amount_rub));
    setMarkup(method.markup_percent);
    setNameRu(method.display_name_ru);
    setNameEn(method.display_name_en);
    setError(null);
    setSaved(false);
    setSettingsOpen(true);
  }

  function closeSettings() {
    if (saving) return;
    setProvider(method.provider);
    setScope(method.scope);
    setMinAmount(String(method.min_amount_rub));
    setMarkup(method.markup_percent);
    setNameRu(method.display_name_ru);
    setNameEn(method.display_name_en);
    setError(null);
    setSaved(false);
    setSettingsOpen(false);
  }

  function commitPriority() {
    if (priorityInput.trim() === "") {
      setPriorityInput(String(position));
      return;
    }
    const requestedPosition = Number(priorityInput);
    if (!Number.isInteger(requestedPosition)) {
      setPriorityInput(String(position));
      return;
    }
    const nextPosition = Math.min(totalMethods, Math.max(1, requestedPosition));
    setPriorityInput(String(nextPosition));
    onMoveToPosition(nextPosition);
  }

  function handlePriorityKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "Enter") return;
    event.preventDefault();
    commitPriority();
  }

  async function confirmDelete() {
    setDeleteConfirmOpen(false);
    setError(null);
    await onDelete(method.id);
  }

  function handleOptionUpdate(updated: AdminPaymentMethodOption) {
    onUpdate({ ...method, options: method.options.map((option) => (option.id === updated.id ? updated : option)) });
  }

  return (
    <div className="flex min-w-0 items-stretch gap-2">
      <div className="flex h-[4.5rem] w-10 shrink-0 flex-col items-center justify-center">
        <button
          type="button"
          onClick={() => onMoveToPosition(position - 1)}
          onMouseDown={(event) => event.preventDefault()}
          disabled={orderDisabled || position <= 1}
          aria-label={t.move_up_label}
          title={t.move_up_label}
          className={buttonVariants({ variant: "ghost", size: "xs", className: "h-6 w-10 px-0 py-0" })}
        >
          <ChevronUp size={14} aria-hidden="true" />
        </button>
        <label className="block h-6 leading-none">
          <span className="sr-only">{t.priority_label}</span>
          <input
            type="number"
            min={0}
            max={totalMethods}
            step={1}
            value={priorityInput}
            onChange={(event) => setPriorityInput(event.target.value)}
            onBlur={commitPriority}
            onKeyDown={handlePriorityKeyDown}
            disabled={orderDisabled}
            aria-label={t.priority_label}
            title={t.priority_label}
            className="block h-6 w-10 appearance-none rounded-md border border-border bg-background/60 p-0 text-center text-sm font-semibold tabular-nums leading-6 focus:outline-hidden focus:border-accent-mid disabled:opacity-50"
          />
        </label>
        <button
          type="button"
          onClick={() => onMoveToPosition(position + 1)}
          onMouseDown={(event) => event.preventDefault()}
          disabled={orderDisabled || position >= totalMethods}
          aria-label={t.move_down_label}
          title={t.move_down_label}
          className={buttonVariants({ variant: "ghost", size: "xs", className: "h-6 w-10 px-0 py-0" })}
        >
          <ChevronDown size={14} aria-hidden="true" />
        </button>
      </div>

      <Card padding="md" className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2 flex-wrap">
            <Badge variant="muted">{t[PROVIDER_LABEL_KEYS[method.provider]]}</Badge>
            <span className="text-sm font-semibold truncate">{method.display_name_ru}</span>
            <span className="text-xs text-muted-foreground truncate">/ {method.display_name_en}</span>
            {!method.enabled && <Badge variant="muted">{t.disabled_badge}</Badge>}
            <span className="hidden sm:inline text-[11px] text-muted-foreground">
              {t.min_amount_label} {method.min_amount_rub} · {t.markup_label} {method.markup_percent}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={openSettings}
              disabled={deletePending}
              className={buttonVariants({ variant: "secondary", size: "xs" })}
            >
              {t.configure_button}
            </button>
            {method.delete_supported === true && (
              <button
                type="button"
                onClick={() => setDeleteConfirmOpen(true)}
                disabled={deleteDisabled}
                className={buttonVariants({ variant: "secondary", size: "xs", className: "border-accent-bright text-accent-bright hover:bg-accent/10" })}
              >
                {deletePending ? t.deleting : t.delete_button}
              </button>
            )}
            <Switch checked={method.enabled} onCheckedChange={handleToggle} disabled={togglePending || deletePending} ariaLabel={method.display_name_ru} />
          </div>
        </div>
        {!settingsOpen && error && <p className="mt-2 text-xs text-accent-bright" role="alert">{error}</p>}
      </Card>
      <ModalPresence>
        {settingsOpen && (
          <Modal
            onClose={closeSettings}
            closeLabel={t.cancel_button}
            width="lg"
            dismissible={!saving}
            labelledBy={`payment-method-settings-${method.id}`}
            panelClassName="max-h-[calc(100vh-2rem)] overflow-y-auto p-4 sm:p-5"
          >
            <h2 id={`payment-method-settings-${method.id}`} className="pr-10 text-base font-semibold">
              {t.configure_button}: {method.display_name_ru}
            </h2>

            <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor={`payment-method-${method.id}-provider`} className="mb-1.5 block text-xs text-muted-foreground">
                  {t.provider_label}
                </label>
                <select
                  id={`payment-method-${method.id}-provider`}
                  value={provider}
                  onChange={(event) => {
                    setProvider(event.target.value as AdminPaymentMethodProvider);
                    setError(null);
                    setSaved(false);
                  }}
                  disabled={saving || providers.length === 1}
                  className={SETTINGS_FIELD_CLASS_NAME}
                >
                  {providers.map((item) => (
                    <option key={item} value={item}>{t[PROVIDER_LABEL_KEYS[item]]}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor={`payment-method-${method.id}-scope`} className="mb-1.5 block text-xs text-muted-foreground">
                  {t.scope_label}
                </label>
                <select
                  id={`payment-method-${method.id}-scope`}
                  value={scope}
                  onChange={(event) => {
                    setScope(event.target.value as PaymentMethodScope);
                    setError(null);
                    setSaved(false);
                  }}
                  disabled={saving}
                  className={SETTINGS_FIELD_CLASS_NAME}
                >
                  {SCOPES.map((item) => (
                    <option key={item} value={item}>{t[SCOPE_LABEL_KEYS[item]]}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor={`payment-method-${method.id}-minimum`} className="mb-1.5 block text-xs text-muted-foreground">
                  {t.min_amount_label}
                </label>
                <input
                  id={`payment-method-${method.id}-minimum`}
                  type="number"
                  min="0"
                  value={minAmount}
                  onChange={(event) => {
                    setMinAmount(event.target.value);
                    setError(null);
                    setSaved(false);
                  }}
                  disabled={saving}
                  className={SETTINGS_FIELD_CLASS_NAME}
                />
              </div>
              <div>
                <label htmlFor={`payment-method-${method.id}-markup`} className="mb-1.5 block text-xs text-muted-foreground">
                  {t.markup_label}
                </label>
                <input
                  id={`payment-method-${method.id}-markup`}
                  type="number"
                  min="0"
                  step="0.01"
                  value={markup}
                  onChange={(event) => {
                    setMarkup(event.target.value);
                    setError(null);
                    setSaved(false);
                  }}
                  disabled={saving}
                  className={SETTINGS_FIELD_CLASS_NAME}
                />
              </div>
              <div>
                <label htmlFor={`payment-method-${method.id}-name-ru`} className="mb-1.5 block text-xs text-muted-foreground">
                  {t.display_name_ru_label}
                </label>
                <input
                  id={`payment-method-${method.id}-name-ru`}
                  type="text"
                  value={nameRu}
                  onChange={(event) => {
                    setNameRu(event.target.value);
                    setError(null);
                    setSaved(false);
                  }}
                  disabled={saving}
                  className={SETTINGS_FIELD_CLASS_NAME}
                />
              </div>
              <div>
                <label htmlFor={`payment-method-${method.id}-name-en`} className="mb-1.5 block text-xs text-muted-foreground">
                  {t.display_name_en_label}
                </label>
                <input
                  id={`payment-method-${method.id}-name-en`}
                  type="text"
                  value={nameEn}
                  onChange={(event) => {
                    setNameEn(event.target.value);
                    setError(null);
                    setSaved(false);
                  }}
                  disabled={saving}
                  className={SETTINGS_FIELD_CLASS_NAME}
                />
              </div>
            </div>

            {method.options.length > 0 && (
              <div className="mt-5 border-t border-border pt-4">
                <h3 className="mb-2 text-xs font-semibold text-muted-foreground">{t.options_heading}</h3>
                <div className="space-y-1.5">
                  {method.options.map((option) => (
                    <PaymentMethodOptionRow key={option.id} methodId={method.id} option={option} t={t} onUpdate={handleOptionUpdate} />
                  ))}
                </div>
              </div>
            )}

            <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-border pt-4">
              <Button type="button" variant="secondary" onClick={closeSettings} disabled={saving}>
                {t.cancel_button}
              </Button>
              <Button type="button" onClick={() => void handleSave()} disabled={saving || !dirty}>
                {saving ? t.saving : t.save_button}
              </Button>
              {saved && <span className="text-xs text-green-500" role="status">{t.saved_notice}</span>}
              {error && <p className="basis-full text-sm text-accent-bright" role="alert">{error}</p>}
            </div>
          </Modal>
        )}
      </ModalPresence>
      <ModalPresence>
        {deleteConfirmOpen && (
          <ConfirmModal
            heading={t.delete_heading}
            description={t.delete_description.replace("{method}", method.display_name_ru)}
            confirmLabel={t.delete_confirm_button}
            cancelLabel={t.cancel_button}
            onConfirm={() => void confirmDelete()}
            onCancel={() => setDeleteConfirmOpen(false)}
          />
        )}
      </ModalPresence>
    </div>
  );
}
