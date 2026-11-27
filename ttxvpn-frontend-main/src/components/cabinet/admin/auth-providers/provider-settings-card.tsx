"use client";

import { useEffect, useRef, useState } from "react";
import { ProviderIcon } from "@/components/ui/provider-icon";
import { Switch } from "@/components/ui/switch";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import type { Translations } from "@/lib/i18n";
import type { AdminProviderOut, AdminProviderStatus } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { resolveAdminAuthProviderUpdateError } from "@/lib/admin-auth-provider-errors";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";

interface ProviderSettingsCardProps {
  active: boolean;
  provider: AdminProviderOut;
  t: Translations["admin_auth_providers"];
  onUpdate: (result: AdminProviderOut) => void;
}

const PROVIDER_LABEL_KEYS = {
  google: "provider_google",
  yandex: "provider_yandex",
  discord: "provider_discord",
  github: "provider_github",
} as const;

const STATUS_STYLE: Record<AdminProviderStatus, string> = {
  active: "text-green-500",
  inactive: "text-accent-bright",
  error: "text-amber-500",
};

const STATUS_DOT_STYLE: Record<AdminProviderStatus, string> = {
  active: "bg-green-500",
  inactive: "bg-accent-bright",
  error: "bg-amber-500",
};

function providerStatus(provider: AdminProviderOut): AdminProviderStatus {
  if (provider.status) return provider.status;
  if (provider.status_error) return "error";
  return provider.enabled && provider.source !== "unconfigured" && provider.client_secret_configured ? "active" : "inactive";
}

function providerStatusLabel(
  provider: AdminProviderOut,
  t: Translations["admin_auth_providers"]
): string {
  const status = providerStatus(provider);
  if (status === "active") return t.status_active;
  if (status === "inactive") return t.status_inactive;
  const errorKey = provider.status_error ? `status_error_${provider.status_error}` : "status_error_generic";
  return t[errorKey as keyof typeof t] as string;
}

async function patchProvider(
  provider: string,
  body: Record<string, unknown>
): Promise<{ ok: true; data: AdminProviderOut } | { ok: false; status: number; error: string; soleLoginCount?: number }> {
  let res: Response;
  try {
    res = await fetch(`/api/cabinet/admin/auth-providers/${provider}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    return { ok: false, status: 503, error: "unavailable" };
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    return {
      ok: false,
      status: res.status,
      error: data?.error ?? "update_failed",
      soleLoginCount: data?.sole_login_users_count,
    };
  }
  return { ok: true, data: stripWriteOnlyFields(data) as AdminProviderOut };
}

export function ProviderSettingsCard({ active, provider, t, onUpdate }: ProviderSettingsCardProps) {
  const [clientId, setClientId] = useState(provider.client_id ?? "");
  const [clientSecretTouched, setClientSecretTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [togglePending, setTogglePending] = useState(false);
  const [lockoutConfirm, setLockoutConfirm] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const credentialsFormRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (!active) {
      credentialsFormRef.current?.reset();
      setClientSecretTouched(false);
    }
  }, [active]);

  const isEnvLocked = provider.source === "env";
  const labelKey = PROVIDER_LABEL_KEYS[provider.provider as keyof typeof PROVIDER_LABEL_KEYS];
  const status = providerStatus(provider);

  function updateErrorMessage(result: { status: number; error: string }): string {
    const detailed = resolveAdminAuthProviderUpdateError(result.error, t);
    if (detailed !== t.update_error) return detailed;
    if (result.status === 422) return t.validation_error;
    if (result.status === 404) return t.not_found_error;
    if (result.status === 503) return t.unavailable_error;
    return detailed;
  }

  async function handleToggle(next: boolean, confirmed = false) {
    setTogglePending(true);
    setError(null);
    const body: Record<string, unknown> = { enabled: next };
    if (confirmed) body.confirm = true;
    const result = await patchProvider(provider.provider, body);
    setTogglePending(false);
    if (result.ok) {
      onUpdate(result.data);
      setLockoutConfirm(null);
      return;
    }
    if (result.error === "sole_login_lockout_confirmation_required" && result.soleLoginCount !== undefined) {
      setLockoutConfirm(result.soleLoginCount);
      return;
    }
    setError(updateErrorMessage(result));
  }

  async function handleSaveCredentials(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setSaving(true);
    setError(null);
    setSaved(false);
    const body: Record<string, unknown> = {};
    if (clientId.trim()) body.client_id = clientId.trim();
    const secret = new FormData(form).get("client_secret");
    addTouchedWriteOnlyField(body, "client_secret", typeof secret === "string" ? secret : "", clientSecretTouched);
    if (Object.keys(body).length === 0) {
      form.reset();
      setClientSecretTouched(false);
      setSaving(false);
      return;
    }
    try {
      const result = await patchProvider(provider.provider, body);
      if (result.ok) {
        onUpdate(result.data);
        setSaved(true);
      } else {
        setError(updateErrorMessage(result));
      }
    } finally {
      form.reset();
      setClientSecretTouched(false);
      setSaving(false);
    }
  }

  function clearClientSecret() {
    const input = credentialsFormRef.current?.elements.namedItem("client_secret");
    if (input instanceof HTMLInputElement) input.value = "";
    setClientSecretTouched(true);
    setSaved(false);
    setError(null);
  }

  return (
    <Card padding="md">
      <div className="flex items-center justify-between gap-4 mb-4">
        <div className="flex items-center gap-3">
          <ProviderIcon provider={provider.provider} size={24} />
          <div>
            <div className="text-sm font-semibold">{t[labelKey]}</div>
            <div className="flex items-center gap-1.5 mt-1 text-xs">
              <span className={`w-1.5 h-1.5 rounded-full ${STATUS_DOT_STYLE[status]}`} aria-hidden="true" />
              <span className={STATUS_STYLE[status]}>{providerStatusLabel(provider, t)}</span>
            </div>
          </div>
        </div>
        <Switch
          checked={provider.enabled}
          onCheckedChange={(next) => handleToggle(next)}
          disabled={togglePending}
          ariaLabel={t[labelKey]}
        />
      </div>

      <MenuPresence>
        {lockoutConfirm !== null && (
          <MenuReveal className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
          <p className="text-amber-500 font-medium mb-2">
            {t.sole_login_warning.replace("{count}", String(lockoutConfirm))}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setLockoutConfirm(null)}
              className="text-xs px-3 py-1.5 rounded-md border border-border hover:bg-muted transition-colors"
            >
              {t.sole_login_cancel}
            </button>
            <button
              type="button"
              onClick={() => handleToggle(false, true)}
              className="text-xs px-3 py-1.5 rounded-md bg-accent/80 text-white hover:opacity-90 transition-opacity"
            >
              {t.sole_login_confirm}
            </button>
          </div>
          </MenuReveal>
        )}
      </MenuPresence>

      {isEnvLocked ? (
        <p className="text-xs text-muted-foreground">{t.env_locked_note}</p>
      ) : (
        <form ref={credentialsFormRef} onSubmit={(event) => void handleSaveCredentials(event)} className="space-y-2.5">
          <div>
            <label className="text-xs text-muted-foreground block mb-1">{t.client_id_label}</label>
            <input
              type="text"
              value={clientId}
              onChange={(e) => setClientId(e.target.value)}
              placeholder={t.client_id_placeholder}
              className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">{t.client_secret_label}</label>
            <div className="flex items-stretch gap-2">
              <input
                id={`${provider.provider}-client-secret`}
                name="client_secret"
                type="password"
                placeholder={provider.client_secret_configured ? t.client_secret_placeholder_set : t.client_secret_placeholder_unset}
                autoComplete="new-password"
                onChange={() => setClientSecretTouched(true)}
                disabled={saving}
                className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
              />
              <button type="button" onClick={clearClientSecret} disabled={saving || !provider.client_secret_configured} className="shrink-0 text-xs px-3 py-1.5 rounded-md border border-border hover:bg-muted transition-colors disabled:opacity-50">
                {t.clear_secret_button}
              </button>
            </div>
          </div>
          <button
            type="submit"
            disabled={saving || (!clientId.trim() && !clientSecretTouched)}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "text-xs" })}
          >
            {saving ? t.saving : t.save_button}
          </button>
          {saved && <span className="ml-3 text-xs text-green-500">{t.saved_notice}</span>}
        </form>
      )}

      {error && <p className="mt-3 text-xs text-accent-bright">{error}</p>}
    </Card>
  );
}
