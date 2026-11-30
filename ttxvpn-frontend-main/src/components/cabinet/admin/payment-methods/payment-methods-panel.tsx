"use client";

import { useState } from "react";
import { PaymentMethodCard } from "@/components/cabinet/admin/payment-methods/payment-method-card";
import type {
  AdminPaymentMethod,
  AdminPaymentMethodCreateInput,
  AdminPaymentMethodKey,
  AdminPaymentMethodProvider,
} from "@/lib/api";
import { ADMIN_PAYMENT_METHOD_DEFINITIONS, paymentMethodDefinition } from "@/lib/payment-method-catalog";
import { movePaymentMethodToPosition } from "@/lib/payment-method-order";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import type { Translations } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

interface PaymentMethodsPanelProps {
  initialMethods: AdminPaymentMethod[] | null;
  t: Translations["admin_payment_methods"];
}

export function PaymentMethodsPanel({ initialMethods, t }: PaymentMethodsPanelProps) {
  const [methods, setMethods] = useState(initialMethods);
  const [createOpen, setCreateOpen] = useState(false);
  const [orderSaving, setOrderSaving] = useState(false);
  const [deletingMethodId, setDeletingMethodId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [deleteSuccess, setDeleteSuccess] = useState(false);

  if (!methods) {
    return <p className="text-sm text-muted-foreground">{t.fetch_error}</p>;
  }

  function handleUpdate(updated: AdminPaymentMethod) {
    setMethods((current) => (current ?? []).map((method) => (method.id === updated.id ? updated : method)));
    setError(null);
    setSaved(false);
    setDeleteSuccess(false);
  }

  async function createMethod(input: AdminPaymentMethodCreateInput): Promise<boolean> {
    setError(null);
    setSaved(false);
    setDeleteSuccess(false);
    try {
      const response = await fetch("/api/cabinet/admin/payment-methods", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.create_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.conflict_error,
          unavailable: t.unavailable_error,
        }));
        return false;
      }
      setMethods((current) => [...(current ?? []), body as AdminPaymentMethod]);
      setCreateOpen(false);
      setSaved(true);
      return true;
    } catch {
      setError(t.unavailable_error);
      return false;
    }
  }

  async function persistOrder(next: AdminPaymentMethod[]) {
    if (orderSaving || deletingMethodId !== null) return;
    const previous = methods ?? [];
    if (next.every((method, index) => method.id === previous[index]?.id)) return;
    setMethods(next);
    setOrderSaving(true);
    setError(null);
    setSaved(false);
    setDeleteSuccess(false);

    try {
      const response = await fetch("/api/cabinet/admin/payment-methods/order", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ method_ids: next.map((method) => method.id) }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setMethods(previous);
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.order_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.order_conflict_error,
          unavailable: t.unavailable_error,
        }));
        return;
      }
      setMethods(body as AdminPaymentMethod[]);
      setSaved(true);
    } catch {
      setMethods(previous);
      setError(t.unavailable_error);
    } finally {
      setOrderSaving(false);
    }
  }

  function moveToPosition(methodId: number, position: number) {
    if (orderSaving || deletingMethodId !== null) return;
    const next = movePaymentMethodToPosition(methods ?? [], methodId, position);
    void persistOrder(next);
  }

  async function deleteMethod(methodId: number): Promise<boolean> {
    if (orderSaving || deletingMethodId !== null) return false;
    setDeletingMethodId(methodId);
    setError(null);
    setSaved(false);
    setDeleteSuccess(false);
    try {
      const response = await fetch(`/api/cabinet/admin/payment-methods/${methodId}`, { method: "DELETE" });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        // 404 payment_method_not_found: already deleted elsewhere, drop the stale row.
        if (response.status === 404) setMethods((current) => (current ?? []).filter((method) => method.id !== methodId));
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.delete_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.conflict_error,
          unavailable: t.unavailable_error,
        }));
        return false;
      }
      setMethods((current) => (current ?? []).filter((method) => method.id !== methodId));
      setDeleteSuccess(true);
      return true;
    } catch {
      setError(t.unavailable_error);
      return false;
    } finally {
      setDeletingMethodId(null);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.section_description}</p>
          </div>
          <Button type="button" onClick={() => { setCreateOpen((current) => !current); setError(null); }}>
            {createOpen ? t.cancel_button : t.create_button}
          </Button>
        </div>
        <p className="mt-4 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs text-muted-foreground">
          {t.order_hint}
        </p>
        {saved && <p className="mt-3 text-xs text-green-500">{t.saved_notice}</p>}
        {deleteSuccess && <p className="mt-3 text-xs text-green-500" role="status">{t.delete_success}</p>}
        {error && <p className="mt-3 text-sm text-accent-bright">{error}</p>}
      </Card>

      {methods.length > 0 && methods.some((method) => method.delete_supported !== true) && (
        <p className="rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs text-muted-foreground" role="note">
          {t.delete_backend_required}
        </p>
      )}

      {createOpen && (
        <CreatePaymentMethodForm t={t} onCancel={() => setCreateOpen(false)} onCreate={createMethod} />
      )}

      {methods.length === 0 ? (
        <Card>
          <p className="text-sm text-muted-foreground">{t.empty_state}</p>
        </Card>
      ) : (
        <div className="space-y-4">
          {methods.map((method, index) => (
            <PaymentMethodCard
              key={method.id}
              method={method}
              position={index + 1}
              totalMethods={methods.length}
              t={t}
              onUpdate={handleUpdate}
              onMoveToPosition={(position) => moveToPosition(method.id, position)}
              orderDisabled={orderSaving || deletingMethodId !== null}
              onDelete={deleteMethod}
              deletePending={deletingMethodId === method.id}
              deleteDisabled={deletingMethodId !== null || orderSaving}
            />
          ))}
        </div>
      )}
    </div>
  );
}

interface CreatePaymentMethodFormProps {
  t: Translations["admin_payment_methods"];
  onCancel: () => void;
  onCreate: (input: AdminPaymentMethodCreateInput) => Promise<boolean>;
}

function CreatePaymentMethodForm({ t, onCancel, onCreate }: CreatePaymentMethodFormProps) {
  const [methodKey, setMethodKey] = useState<AdminPaymentMethodKey>("sbp");
  const [provider, setProvider] = useState<AdminPaymentMethodProvider>("platega");
  const [minAmount, setMinAmount] = useState("100");
  const [markup, setMarkup] = useState("0");
  const [pending, setPending] = useState(false);
  const [validationError, setValidationError] = useState(false);
  const definition = paymentMethodDefinition(methodKey) ?? ADMIN_PAYMENT_METHOD_DEFINITIONS[0];

  function selectMethod(next: AdminPaymentMethodKey) {
    const nextDefinition = paymentMethodDefinition(next) ?? ADMIN_PAYMENT_METHOD_DEFINITIONS[0];
    setMethodKey(next);
    setProvider(nextDefinition.providers[0]);
    setValidationError(false);
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const min = Number(minAmount);
    const markupValue = Number(markup);
    if (!Number.isFinite(min) || min < 0 || !Number.isFinite(markupValue) || markupValue < 0) {
      setValidationError(true);
      return;
    }
    setValidationError(false);
    setPending(true);
    const success = await onCreate({
      provider,
      method_key: methodKey,
      min_amount_rub: Math.round(min),
      markup_percent: markupValue,
      display_name_ru: definition.label,
      display_name_en: definition.label,
      scope: provider === "rollypay" ? "bot" : "both",
      enabled: true,
    });
    setPending(false);
    if (success) {
      setMethodKey("sbp");
      setProvider("platega");
      setMinAmount("100");
      setMarkup("0");
    }
  }

  return (
    <Card>
      <h3 className="text-base font-semibold">{t.create_heading}</h3>
      <p className="mt-1 text-sm text-muted-foreground">{t.create_description}</p>
      <form onSubmit={(event) => void submit(event)} className="mt-5 space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor="new-payment-method" className="mb-1.5 block text-xs text-muted-foreground">{t.method_label}</label>
            <select
              id="new-payment-method"
              value={methodKey}
              onChange={(event) => selectMethod(event.target.value as AdminPaymentMethodKey)}
              disabled={pending}
              className="w-full rounded-md border border-border bg-background/60 px-3 py-2 text-sm focus:border-accent-mid focus:outline-hidden disabled:opacity-50"
            >
              {ADMIN_PAYMENT_METHOD_DEFINITIONS.map((item) => (
                <option key={item.key} value={item.key}>{item.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="new-payment-provider" className="mb-1.5 block text-xs text-muted-foreground">{t.provider_label}</label>
            <select
              id="new-payment-provider"
              value={provider}
              onChange={(event) => setProvider(event.target.value as AdminPaymentMethodProvider)}
              disabled={pending || definition.providers.length === 1}
              className="w-full rounded-md border border-border bg-background/60 px-3 py-2 text-sm focus:border-accent-mid focus:outline-hidden disabled:opacity-50"
            >
              {definition.providers.map((item) => (
                <option key={item} value={item}>{t[`provider_${item}` as keyof typeof t] as string}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="new-payment-min" className="mb-1.5 block text-xs text-muted-foreground">{t.min_amount_label}</label>
            <input id="new-payment-min" type="number" min="0" step="1" value={minAmount} onChange={(event) => { setMinAmount(event.target.value); setValidationError(false); }} disabled={pending} className="w-full rounded-md border border-border bg-background/60 px-3 py-2 text-sm focus:border-accent-mid focus:outline-hidden disabled:opacity-50" />
          </div>
        </div>
        <div className="max-w-sm">
          <label htmlFor="new-payment-markup" className="mb-1.5 block text-xs text-muted-foreground">{t.markup_label}</label>
          <input id="new-payment-markup" type="number" min="0" step="0.01" value={markup} onChange={(event) => { setMarkup(event.target.value); setValidationError(false); }} disabled={pending} className="w-full rounded-md border border-border bg-background/60 px-3 py-2 text-sm focus:border-accent-mid focus:outline-hidden disabled:opacity-50" />
          {validationError && <p className="mt-1 text-xs text-accent-bright">{t.validation_error}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={pending}>{pending ? t.saving : t.create_button}</Button>
          <Button type="button" variant="secondary" onClick={onCancel} disabled={pending}>{t.cancel_button}</Button>
        </div>
      </form>
    </Card>
  );
}
