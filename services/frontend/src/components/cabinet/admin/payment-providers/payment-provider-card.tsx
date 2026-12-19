"use client";

import { useRef, useState } from "react";
import { Check, CreditCard } from "lucide-react";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import { MOXIN_DEFAULT_PAYMENT_TIMEOUT_MINUTES, isMoxinConfigured, parseMoxinPaymentTimeout, parseMoxinShopId } from "@/lib/admin-moxin";
import { isPayment2328ApiKeyInput, isPayment2328ProjectUuidInput, parsePayment2328PaymentTimeout } from "@/lib/admin-2328pay";
import { isCisPayApiKeyInput, isCisPayMerchantIdInput } from "@/lib/admin-cispay";
import { isAnoreApiKeyInput, isAnoreWebhookSecretInput, parseAnoreShopId } from "@/lib/admin-anore";
import { isRollyPayApiKeyInput, isRollyPayWebhookSecretInput } from "@/lib/admin-rollypay";
import type { AdminPaymentProvider } from "@/lib/api/admin-payment-providers";
import type { AdminPaymentProviderName } from "@/lib/admin-payment-provider-types";
import type { Translations } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";

interface PaymentProviderCardProps {
  provider: AdminPaymentProvider;
  t: Translations["admin_payment_providers"];
  onUpdate: (provider: AdminPaymentProvider) => void;
}

const DEFAULT_PAYMENT_TEMPLATES = {
  description_subscription_ru: "Оплата подписки аккаунта: {db_number}",
  description_subscription_en: "Account subscription payment: {db_number}",
  description_topup_ru: "Пополнения баланса аккаунта: {db_number}",
  description_topup_en: "Account balance top-up: {db_number}",
} as const;

type TemplateLanguage = "ru" | "en";
type SecretName = "merchant_id" | "api_key" | "public_key" | "webhook_secret" | "cash_key";

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function providerLabel(provider: AdminPaymentProviderName, t: Translations["admin_payment_providers"]): string {
  return t[`provider_${provider}` as keyof typeof t] as string;
}

export function PaymentProviderCard({ provider, t, onUpdate }: PaymentProviderCardProps) {
  const isPayment2328 = provider.provider === "2328pay";
  const isCisPay = provider.provider === "cispay";
  const isAnore = provider.provider === "anore";
  const isRollyPay = provider.provider === "rollypay";
  const hasTemplates = provider.provider === "platega" || provider.provider === "moxin" || isPayment2328 || isCisPay || isAnore || isRollyPay;
  const hasPaymentTimeout = provider.provider === "moxin" || isPayment2328;
  const defaults = hasTemplates ? DEFAULT_PAYMENT_TEMPLATES : null;
  const [webhookPath, setWebhookPath] = useState(provider.webhook_path);
  const [subscriptionRu, setSubscriptionRu] = useState(provider.description_subscription_ru ?? defaults?.description_subscription_ru ?? "");
  const [subscriptionEn, setSubscriptionEn] = useState(provider.description_subscription_en ?? defaults?.description_subscription_en ?? "");
  const [topupRu, setTopupRu] = useState(provider.description_topup_ru ?? defaults?.description_topup_ru ?? "");
  const [topupEn, setTopupEn] = useState(provider.description_topup_en ?? defaults?.description_topup_en ?? "");
  const [templateLanguage, setTemplateLanguage] = useState<TemplateLanguage>("ru");
  const [starsRate, setStarsRate] = useState(String(provider.stars_to_rub_rate ?? 1));
  const [merchantTouched, setMerchantTouched] = useState(false);
  const [apiKeyTouched, setApiKeyTouched] = useState(false);
  const [publicKeyTouched, setPublicKeyTouched] = useState(false);
  const [webhookSecretTouched, setWebhookSecretTouched] = useState(false);
  const [cashKeyTouched, setCashKeyTouched] = useState(false);
  const [shopId, setShopId] = useState(String(provider.shop_id ?? ""));
  const [paymentTimeout, setPaymentTimeout] = useState(String(provider.payment_timeout_minutes ?? MOXIN_DEFAULT_PAYMENT_TIMEOUT_MINUTES));
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [providerToggleSaving, setProviderToggleSaving] = useState(false);
  const [providerToggleSaved, setProviderToggleSaved] = useState(false);
  const [providerToggleError, setProviderToggleError] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const controlsDisabled = saving || providerToggleSaving;

  function clearSecret(name: SecretName) {
    const input = formRef.current?.elements.namedItem(name);
    if (input instanceof HTMLInputElement) input.value = "";
    if (name === "merchant_id") setMerchantTouched(true);
    else if (name === "api_key") setApiKeyTouched(true);
    else if (name === "public_key") setPublicKeyTouched(true);
    else if (name === "cash_key") setCashKeyTouched(true);
    else setWebhookSecretTouched(true);
    setSaved(false);
    setError(null);
  }

  async function toggleProvider(enabled: boolean) {
    if (typeof provider.enabled !== "boolean" || enabled === provider.enabled || providerToggleSaving) return;
    setProviderToggleSaving(true);
    setProviderToggleSaved(false);
    setProviderToggleError(null);
    setError(null);

    try {
      const response = await fetch(`/api/cabinet/admin/payment-providers/${provider.provider}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setProviderToggleError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.provider_toggle_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.conflict_error,
          unavailable: t.unavailable_error,
        }));
        return;
      }
      if (!body || typeof body.enabled !== "boolean") {
        setProviderToggleError(t.provider_toggle_backend_required);
        return;
      }

      onUpdate(stripWriteOnlyFields(body) as AdminPaymentProvider);
      setProviderToggleSaved(true);
    } catch {
      setProviderToggleError(t.provider_toggle_error);
    } finally {
      setProviderToggleSaving(false);
    }
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    const form = event.currentTarget;
    const formData = new FormData(form);
    const payload: Record<string, unknown> = {};
    if (provider.provider !== "stars") {
      if (isAnore) {
        const id = parseAnoreShopId(shopId);
        if (id === undefined) {
          setError(t.anore_shop_id_error);
          setSaving(false);
          return;
        }
        const apiKey = String(formData.get("api_key") ?? "");
        const webhookSecret = String(formData.get("webhook_secret") ?? "");
        const invalid = apiKeyTouched && !isAnoreApiKeyInput(apiKey)
          ? t.anore_api_key_error
          : webhookSecretTouched && !isAnoreWebhookSecretInput(webhookSecret)
            ? t.anore_webhook_secret_error
            : null;
        if (invalid) {
          setError(invalid);
          setSaving(false);
          return;
        }
        if (id !== provider.shop_id) payload.shop_id = id;
        addTouchedWriteOnlyField(payload, "api_key", apiKey, apiKeyTouched);
        addTouchedWriteOnlyField(payload, "webhook_secret", webhookSecret, webhookSecretTouched);
      } else if (isRollyPay) {
        const apiKey = String(formData.get("api_key") ?? "");
        const webhookSecret = String(formData.get("webhook_secret") ?? "");
        const invalid = apiKeyTouched && !isRollyPayApiKeyInput(apiKey)
          ? t.rollypay_api_key_error
          : webhookSecretTouched && !isRollyPayWebhookSecretInput(webhookSecret)
            ? t.rollypay_webhook_secret_error
            : null;
        if (invalid) {
          setError(invalid);
          setSaving(false);
          return;
        }
        addTouchedWriteOnlyField(payload, "api_key", apiKey, apiKeyTouched);
        addTouchedWriteOnlyField(payload, "webhook_secret", webhookSecret, webhookSecretTouched);
      } else if (provider.provider === "moxin") {
        const id = parseMoxinShopId(shopId);
        if (id === undefined) {
          setError(t.shop_id_invalid_error);
          setSaving(false);
          return;
        }
        const timeout = parseMoxinPaymentTimeout(paymentTimeout);
        if (timeout === undefined) {
          setError(t.payment_timeout_invalid_error);
          setSaving(false);
          return;
        }
        if (id !== provider.shop_id) payload.shop_id = id;
        // Empty resets to the backend default; an unchanged value is not sent.
        if (timeout !== provider.payment_timeout_minutes) payload.payment_timeout_minutes = timeout;
        addTouchedWriteOnlyField(payload, "public_key", String(formData.get("public_key") ?? ""), publicKeyTouched);
        addTouchedWriteOnlyField(payload, "webhook_secret", String(formData.get("webhook_secret") ?? ""), webhookSecretTouched);
        addTouchedWriteOnlyField(payload, "cash_key", String(formData.get("cash_key") ?? ""), cashKeyTouched);
      } else {
        const merchantId = String(formData.get("merchant_id") ?? "");
        const apiKey = String(formData.get("api_key") ?? "");
        if (isPayment2328) {
          const timeout = parsePayment2328PaymentTimeout(paymentTimeout);
          const invalid = timeout === undefined ? t["2328pay_payment_timeout_invalid_error"]
            : merchantTouched && !isPayment2328ProjectUuidInput(merchantId) ? t["2328pay_merchant_id_error"]
            : apiKeyTouched && !isPayment2328ApiKeyInput(apiKey) ? t["2328pay_api_key_error"]
            : null;
          if (invalid) {
            setError(invalid);
            setSaving(false);
            return;
          }
          if (timeout !== provider.payment_timeout_minutes) payload.payment_timeout_minutes = timeout;
        }
        if (isCisPay) {
          const invalid = merchantTouched && !isCisPayMerchantIdInput(merchantId)
            ? t.cispay_merchant_id_error
            : apiKeyTouched && !isCisPayApiKeyInput(apiKey)
              ? t.cispay_api_key_error
              : null;
          if (invalid) {
            setError(invalid);
            setSaving(false);
            return;
          }
        }
        addTouchedWriteOnlyField(payload, "merchant_id", isPayment2328 || isCisPay ? merchantId.trim() : merchantId, merchantTouched);
      }
      if (!isAnore && !isRollyPay) addTouchedWriteOnlyField(payload, "api_key", String(formData.get("api_key") ?? ""), apiKeyTouched);
    }

    if (provider.provider !== "stars" && webhookPath !== provider.webhook_path) payload.webhook_path = webhookPath;
    if (hasTemplates) {
      const currentSubscriptionRu = provider.description_subscription_ru ?? DEFAULT_PAYMENT_TEMPLATES.description_subscription_ru;
      const currentSubscriptionEn = provider.description_subscription_en ?? DEFAULT_PAYMENT_TEMPLATES.description_subscription_en;
      const currentTopupRu = provider.description_topup_ru ?? DEFAULT_PAYMENT_TEMPLATES.description_topup_ru;
      const currentTopupEn = provider.description_topup_en ?? DEFAULT_PAYMENT_TEMPLATES.description_topup_en;
      if (subscriptionRu !== currentSubscriptionRu) payload.description_subscription_ru = subscriptionRu;
      if (subscriptionEn !== currentSubscriptionEn) payload.description_subscription_en = subscriptionEn;
      if (topupRu !== currentTopupRu) payload.description_topup_ru = topupRu;
      if (topupEn !== currentTopupEn) payload.description_topup_en = topupEn;
    }
    if (provider.provider === "stars") {
      const rate = Number(starsRate);
      if (!Number.isFinite(rate) || rate <= 0) {
        setError(t.rate_invalid_error);
        setSaving(false);
        return;
      }
      if (rate !== (provider.stars_to_rub_rate ?? 1)) payload.stars_to_rub_rate = rate;
    }

    try {
      const response = await fetch(`/api/cabinet/admin/payment-providers/${provider.provider}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.save_error,
          validation: t.validation_error,
          notFound: t.not_found_error,
          conflict: t.conflict_error,
          unavailable: t.unavailable_error,
          details: {
            invalid_payment_webhook_path: t.invalid_webhook_error,
            invalid_payment_description_template: isCisPay ? t.cispay_template_invalid_error : t.invalid_template_error,
            unknown_payment_description_placeholder: t.unknown_placeholder_error,
            duplicate_payment_webhook_path: t.duplicate_webhook_error,
            webhook_not_supported_for_stars: t.webhook_not_supported_error,
            rate_only_for_stars: t.rate_only_for_stars_error,
            moxin_fields_only: t.moxin_fields_only_error,
            moxin_uses_shop_id: t.moxin_shop_id_error,
            invalid_moxin_secret: t.moxin_secret_error,
            invalid_moxin_webhook_secret: t.moxin_webhook_secret_error,
            invalid_moxin_cash_key: t.moxin_cash_key_error,
            invalid_payment_provider_secret: t.invalid_secret_error,
            invalid_cispay_api_key: t.cispay_api_key_error,
            invalid_anore_api_key: t.anore_api_key_error,
            invalid_anore_webhook_secret: t.anore_webhook_secret_error,
            anore_uses_shop_id: t.anore_uses_shop_id,
            invalid_rollypay_api_key: t.rollypay_api_key_error,
            invalid_rollypay_webhook_secret: t.rollypay_webhook_secret_error,
            rollypay_uses_api_key: t.rollypay_uses_api_key,
            invalid_payment_provider_field: isRollyPay ? t.rollypay_fields_only_error : t.anore_fields_only_error,
            invalid_payment_timeout: t["2328pay_payment_timeout_invalid_error"],
          },
        }));
        return;
      }
      const updated = stripWriteOnlyFields(body) as AdminPaymentProvider;
      onUpdate(updated);
      if (hasPaymentTimeout) setPaymentTimeout(String(updated.payment_timeout_minutes ?? MOXIN_DEFAULT_PAYMENT_TIMEOUT_MINUTES));
      setSaved(true);
    } catch {
      setError(t.unavailable_error);
    } finally {
      form.reset();
      setMerchantTouched(false);
      setApiKeyTouched(false);
      setPublicKeyTouched(false);
      setWebhookSecretTouched(false);
      setCashKeyTouched(false);
      setSaving(false);
    }
  }

  return (
    <Card padding="md">
      <div className="mb-4 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          <CreditCard size={20} className="mt-0.5 shrink-0 text-accent-bright" />
          <div className="min-w-0">
            <h3 className="text-base font-semibold">{providerLabel(provider.provider, t)}</h3>
            <p className="mt-1 text-xs text-muted-foreground">{t.description}</p>
            {provider.provider === "moxin" && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Badge variant={isMoxinConfigured(provider) ? "default" : "muted"}>
                  {isMoxinConfigured(provider) ? t.moxin_ready : t.moxin_incomplete}
                </Badge>
                <Badge variant={provider.auth_mode ? "default" : "muted"}>
                  {provider.auth_mode === "account" ? t.auth_mode_account : provider.auth_mode === "cash" ? t.auth_mode_cash : t.auth_mode_none}
                </Badge>
              </div>
            )}
            {isPayment2328 && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Badge variant={provider.ready === true ? "default" : "muted"}>
                  {provider.ready === true ? t.moxin_ready : t.moxin_incomplete}
                </Badge>
              </div>
            )}
            {isCisPay && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Badge variant={provider.ready === true ? "default" : "muted"}>
                  {provider.ready === true ? t.cispay_ready : t.cispay_incomplete}
                </Badge>
              </div>
            )}
            {isAnore && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Badge variant={provider.ready === true ? "default" : "muted"}>
                  {provider.ready === true ? t.anore_ready : t.anore_incomplete}
                </Badge>
              </div>
            )}
            {isRollyPay && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Badge variant={provider.ready === true ? "default" : "muted"}>
                  {provider.ready === true ? t.rollypay_ready : t.rollypay_incomplete}
                </Badge>
              </div>
            )}
          </div>
        </div>
        <div className="w-full sm:max-w-sm">
          {typeof provider.enabled === "boolean" ? (
            <>
              <div className="flex items-center justify-between gap-4">
                <div>
                  <p className="text-sm font-medium">{t.provider_toggle_label}</p>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {providerToggleSaving ? t.saving : provider.enabled ? t.provider_enabled : t.provider_disabled}
                  </p>
                </div>
                <Switch
                  checked={provider.enabled}
                  onCheckedChange={(enabled) => void toggleProvider(enabled)}
                  disabled={controlsDisabled}
                  ariaLabel={`${providerLabel(provider.provider, t)}: ${t.provider_toggle_label}`}
                />
              </div>
              <p className="mt-2 text-xs text-muted-foreground">{t.provider_toggle_hint}</p>
              {providerToggleSaved && <p className="mt-2 text-xs text-green-500" role="status">{t.provider_toggle_saved}</p>}
              {providerToggleError && <p className="mt-2 text-sm text-accent-bright" role="alert">{providerToggleError}</p>}
            </>
          ) : (
            <p className="rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs text-amber-500" role="note">
              {t.provider_toggle_backend_required}
            </p>
          )}
        </div>
      </div>

      <form ref={formRef} onSubmit={(event) => void save(event)} className="space-y-4">
        {provider.provider === "moxin" && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">{t.moxin_setup_hint}</p>
            <label htmlFor="moxin-shop-id" className="text-xs text-muted-foreground block">{t.shop_id_label}</label>
            <input id="moxin-shop-id" inputMode="numeric" value={shopId} onChange={(event) => { setShopId(event.target.value); setSaved(false); setError(null); }} disabled={controlsDisabled} className={inputClass()} />
            <p className="text-xs text-muted-foreground">{t.shop_id_hint}</p>
            <p className="text-xs text-muted-foreground">{t.auth_mode_hint}</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <SecretField idPrefix="moxin" name="public_key" label={t.public_key_label} hint={t.public_key_hint} configured={provider.public_key_configured} onChange={() => setPublicKeyTouched(true)} onClear={() => clearSecret("public_key")} disabled={controlsDisabled} t={t} />
              <SecretField idPrefix="moxin" name="api_key" label={t.moxin_api_key_label} hint={t.moxin_api_key_hint} configured={provider.api_key_configured} onChange={() => setApiKeyTouched(true)} onClear={() => clearSecret("api_key")} disabled={controlsDisabled} t={t} />
              <SecretField idPrefix="moxin" name="cash_key" label={t.cash_key_label} hint={t.cash_key_hint} configured={provider.cash_key_configured} onChange={() => setCashKeyTouched(true)} onClear={() => clearSecret("cash_key")} disabled={controlsDisabled} t={t} />
              <SecretField idPrefix="moxin" name="webhook_secret" label={t.webhook_secret_label} hint={t.webhook_secret_hint} configured={provider.webhook_secret_configured} onChange={() => setWebhookSecretTouched(true)} onClear={() => clearSecret("webhook_secret")} disabled={controlsDisabled} t={t} />
            </div>
            <div>
              <label htmlFor="moxin-payment-timeout" className="text-xs text-muted-foreground block mb-1.5">{t.payment_timeout_label}</label>
              <input id="moxin-payment-timeout" inputMode="numeric" value={paymentTimeout} onChange={(event) => { setPaymentTimeout(event.target.value); setSaved(false); setError(null); }} disabled={controlsDisabled} className={inputClass()} />
              <p className="mt-1 text-xs text-muted-foreground">{t.payment_timeout_hint}</p>
            </div>
          </div>
        )}
        {isAnore && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">{t.anore_setup_hint}</p>
            <label htmlFor="anore-shop-id" className="text-xs text-muted-foreground block">{t.anore_shop_id_label}</label>
            <input id="anore-shop-id" inputMode="numeric" value={shopId} onChange={(event) => { setShopId(event.target.value); setSaved(false); setError(null); }} disabled={controlsDisabled} className={inputClass()} />
            <p className="text-xs text-muted-foreground">{t.anore_shop_id_hint}</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <SecretField idPrefix="anore" name="api_key" label={t.anore_api_key_label} hint={t.anore_api_key_hint} configured={provider.api_key_configured} onChange={() => setApiKeyTouched(true)} onClear={() => clearSecret("api_key")} disabled={controlsDisabled} t={t} />
              <SecretField idPrefix="anore" name="webhook_secret" label={t.anore_webhook_secret_label} hint={t.anore_webhook_secret_hint} configured={provider.webhook_secret_configured} onChange={() => setWebhookSecretTouched(true)} onClear={() => clearSecret("webhook_secret")} disabled={controlsDisabled} t={t} />
            </div>
          </div>
        )}
        {isRollyPay && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">{t.rollypay_setup_hint}</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <SecretField idPrefix="rollypay" name="api_key" label={t.rollypay_api_key_label} hint={t.rollypay_api_key_hint} configured={provider.api_key_configured} onChange={() => setApiKeyTouched(true)} onClear={() => clearSecret("api_key")} disabled={controlsDisabled} t={t} />
              <SecretField idPrefix="rollypay" name="webhook_secret" label={t.rollypay_webhook_secret_label} hint={t.rollypay_webhook_secret_hint} configured={provider.webhook_secret_configured} onChange={() => setWebhookSecretTouched(true)} onClear={() => clearSecret("webhook_secret")} disabled={controlsDisabled} t={t} />
            </div>
          </div>
        )}
        {isPayment2328 && <p className="text-xs text-muted-foreground">{t["2328pay_setup_hint"]}</p>}
        {isCisPay && <p className="text-xs text-muted-foreground">{t.cispay_setup_hint}</p>}
        {provider.provider !== "stars" && provider.provider !== "moxin" && !isAnore && !isRollyPay && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <SecretField idPrefix={provider.provider} name="merchant_id" label={isPayment2328 ? t["2328pay_merchant_id_label"] : isCisPay ? t.cispay_merchant_id_label : t.merchant_id_label} hint={isPayment2328 ? t["2328pay_merchant_id_hint"] : isCisPay ? t.cispay_merchant_id_hint : undefined} configured={provider.merchant_id_configured} onChange={() => setMerchantTouched(true)} onClear={() => clearSecret("merchant_id")} disabled={controlsDisabled} t={t} />
            <SecretField idPrefix={provider.provider} name="api_key" label={isPayment2328 ? t["2328pay_api_key_label"] : isCisPay ? t.cispay_api_key_label : t.api_key_label} hint={isPayment2328 ? t["2328pay_api_key_hint"] : isCisPay ? t.cispay_api_key_hint : undefined} configured={provider.api_key_configured} onChange={() => setApiKeyTouched(true)} onClear={() => clearSecret("api_key")} disabled={controlsDisabled} t={t} />
          </div>
        )}
        {isPayment2328 && (
          <div>
            <label htmlFor="2328pay-payment-timeout" className="text-xs text-muted-foreground block mb-1.5">{t.payment_timeout_label}</label>
            <input id="2328pay-payment-timeout" inputMode="numeric" value={paymentTimeout} onChange={(event) => { setPaymentTimeout(event.target.value); setSaved(false); setError(null); }} disabled={controlsDisabled} className={inputClass()} />
            <p className="mt-1 text-xs text-muted-foreground">{t["2328pay_payment_timeout_hint"]}</p>
          </div>
        )}

        {provider.provider !== "stars" && (
          <div>
            <label htmlFor={`${provider.provider}-webhook-path`} className="text-xs text-muted-foreground block mb-1.5">{t.webhook_path_label}</label>
            <input id={`${provider.provider}-webhook-path`} value={webhookPath} onChange={(event) => { setWebhookPath(event.target.value); setSaved(false); setError(null); }} disabled={controlsDisabled} className={inputClass()} />
          </div>
        )}

        {hasTemplates && (
          <div className="rounded-lg border border-border bg-background/40 p-4 space-y-4">
            <div>
              <h4 className="text-sm font-semibold">{t.templates_heading}</h4>
              <p className="mt-1 text-xs text-muted-foreground">{t.templates_description}</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-xs text-muted-foreground">{t.template_language_label}</span>
              <div className="inline-flex rounded-lg border border-border p-0.5" role="group" aria-label={t.template_language_label}>
                {(["ru", "en"] as const).map((language) => (
                  <button
                    key={language}
                    type="button"
                    onClick={() => setTemplateLanguage(language)}
                    disabled={controlsDisabled}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${templateLanguage === language ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground"}`}
                  >
                    {language === "ru" ? t.template_language_ru : t.template_language_en}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {templateLanguage === "ru" ? (
                <>
                  <TemplateField id={`${provider.provider}-subscription-ru`} label={t.subscription_ru_label} value={subscriptionRu} onChange={setSubscriptionRu} disabled={controlsDisabled} t={t} />
                  <TemplateField id={`${provider.provider}-topup-ru`} label={t.topup_ru_label} value={topupRu} onChange={setTopupRu} disabled={controlsDisabled} t={t} />
                </>
              ) : (
                <>
                  <TemplateField id={`${provider.provider}-subscription-en`} label={t.subscription_en_label} value={subscriptionEn} onChange={setSubscriptionEn} disabled={controlsDisabled} t={t} />
                  <TemplateField id={`${provider.provider}-topup-en`} label={t.topup_en_label} value={topupEn} onChange={setTopupEn} disabled={controlsDisabled} t={t} />
                </>
              )}
            </div>
          </div>
        )}

        {provider.provider === "stars" && (
          <div>
            <label htmlFor="stars-to-rub-rate" className="text-xs text-muted-foreground block mb-1.5">{t.stars_rate_label}</label>
            <input id="stars-to-rub-rate" inputMode="decimal" value={starsRate} onChange={(event) => { setStarsRate(event.target.value); setSaved(false); setError(null); }} disabled={controlsDisabled} className={inputClass()} />
            <p className="mt-1 text-xs text-muted-foreground">{t.stars_rate_hint}</p>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" disabled={controlsDisabled}>{saving ? t.saving : t.save_button}</Button>
          {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.saved_notice}</span>}
        </div>
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </form>
    </Card>
  );
}

interface SecretFieldProps {
  idPrefix: string;
  name: SecretName;
  label: string;
  hint?: string;
  configured: boolean;
  onChange: () => void;
  onClear: () => void;
  disabled: boolean;
  t: Translations["admin_payment_providers"];
}

function SecretField({ idPrefix, name, label, hint, configured, onChange, onClear, disabled, t }: SecretFieldProps) {
  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
        <label htmlFor={`${idPrefix}-${name}-field`} className="text-xs text-muted-foreground">{label}</label>
        <span className="text-xs text-muted-foreground">{t.configured_label}: {configured ? t.configured_yes : t.configured_no}</span>
      </div>
      <div className="flex items-stretch gap-2">
        <input id={`${idPrefix}-${name}-field`} name={name} maxLength={name === "merchant_id" ? 512 : 4096} type="password" autoComplete="new-password" placeholder={configured ? t.secret_replace_placeholder : t.secret_unset_placeholder} onChange={onChange} disabled={disabled} className={inputClass()} />
        <Button type="button" variant="secondary" size="sm" onClick={onClear} disabled={disabled || !configured}>{t.clear_secret_button}</Button>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">{hint ? `${hint} ` : ""}{t.secret_write_only_hint}</p>
    </div>
  );
}

interface TemplateFieldProps {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  t: Translations["admin_payment_providers"];
}

function TemplateField({ id, label, value, onChange, disabled, t }: TemplateFieldProps) {
  return (
    <div>
      <label htmlFor={id} className="text-xs text-muted-foreground block mb-1.5">{label}</label>
      <textarea id={id} value={value} onChange={(event) => onChange(event.target.value)} disabled={disabled} className={`${inputClass()} min-h-24 resize-y`} />
      <p className="mt-1 text-xs text-muted-foreground">{t.placeholders_hint}</p>
    </div>
  );
}
