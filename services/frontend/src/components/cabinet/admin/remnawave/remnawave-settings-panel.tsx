"use client";

import { useMemo, useRef, useState } from "react";
import { Check } from "lucide-react";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import { remnawaveApiKeyRequired } from "@/lib/admin-remnawave";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import type { AdminRemnawaveSettings, AdminRemnawaveSettingsUpdate, AdminRemnawaveSubscriptionPage } from "@/lib/api";
import type { Translations } from "@/lib/i18n";

interface RemnawaveSettingsPanelProps {
  initialSettings: AdminRemnawaveSettings | null;
  pages: AdminRemnawaveSubscriptionPage[] | null;
  initialError: "not_found" | "unavailable" | "fetch" | null;
  t: Translations["admin"];
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const CUSTOM_VALUE = "__custom__";

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

export function RemnawaveSettingsPanel({ initialSettings, pages, initialError, t }: RemnawaveSettingsPanelProps) {
  const [settings, setSettings] = useState(initialSettings);
  const [selectedId, setSelectedId] = useState(initialSettings?.subscription_page_id ?? "");
  const [customUuid, setCustomUuid] = useState("");
  const [remnawaveUrl, setRemnawaveUrl] = useState(initialSettings?.remnawave_url ?? "");
  const [apiKeyTouched, setApiKeyTouched] = useState(false);
  const [pending, setPending] = useState<"save" | "reset" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);

  const options = useMemo(() => {
    if (!settings) return pages ?? [];
    const known = new Set<string>();
    const result: AdminRemnawaveSubscriptionPage[] = [];
    const add = (page: AdminRemnawaveSubscriptionPage) => {
      if (known.has(page.uuid)) return;
      known.add(page.uuid);
      result.push(page);
    };
    add({ uuid: settings.default_subscription_page_id, name: t.remnawave_default_badge, view_position: -1 });
    for (const page of pages ?? []) add(page);
    if (settings.subscription_page_id && !known.has(settings.subscription_page_id)) {
      add({ uuid: settings.subscription_page_id, name: settings.subscription_page_id, view_position: Number.MAX_SAFE_INTEGER });
    }
    return result;
  }, [pages, settings, t.remnawave_default_badge]);

  const apiKeyRequired = settings ? remnawaveApiKeyRequired(settings.remnawave_url, remnawaveUrl, settings.api_key_configured) : false;
  const isKnownSelection = options.some((page) => page.uuid === selectedId);
  const selectionValue = customUuid.trim() ? CUSTOM_VALUE : (isKnownSelection ? selectedId : CUSTOM_VALUE);

  async function save(input: AdminRemnawaveSettingsUpdate, kind: "save" | "reset") {
    setPending(kind);
    setError(null);
    setSaved(false);
    try {
      const response = await fetch("/api/cabinet/admin/remnawave/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.remnawave_save_error,
          validation: t.remnawave_validation_error,
          notFound: t.remnawave_not_found,
          conflict: t.remnawave_conflict_error,
          unavailable: t.remnawave_unavailable,
          details: {
            invalid_remnawave_url: t.remnawave_invalid_url,
            remnawave_api_key_required: t.remnawave_api_key_required,
          },
        }));
        return;
      }
      const updated = stripWriteOnlyFields(body) as AdminRemnawaveSettings;
      setSettings(updated);
      setSelectedId(updated.subscription_page_id);
      setCustomUuid("");
      setRemnawaveUrl(updated.remnawave_url ?? "");
      setSaved(true);
    } catch {
      setError(t.remnawave_unavailable);
    } finally {
      formRef.current?.reset();
      setApiKeyTouched(false);
      setPending(null);
    }
  }

  function handleSave() {
    if (!settings) return;
    const value = customUuid.trim() || selectedId.trim();
    if (!UUID_PATTERN.test(value)) {
      setError(t.remnawave_invalid_uuid);
      setSaved(false);
      return;
    }

    const payload: Record<string, unknown> = {
      subscription_page_id: value,
    };
    if (remnawaveUrl.trim() !== (settings.remnawave_url ?? "").trim()) {
      payload.remnawave_url = remnawaveUrl.trim() || null;
    }
    const formValue = formRef.current ? new FormData(formRef.current).get("api_key") : null;
    if (apiKeyRequired && !apiKeyTouched) {
      setError(t.remnawave_api_key_required);
      setSaved(false);
      return;
    }
    addTouchedWriteOnlyField(payload, "api_key", typeof formValue === "string" ? formValue : "", apiKeyTouched);
    void save(payload as AdminRemnawaveSettingsUpdate, "save");
  }

  function clearApiKey() {
    const input = formRef.current?.elements.namedItem("api_key");
    if (input instanceof HTMLInputElement) input.value = "";
    setApiKeyTouched(true);
    setSaved(false);
    setError(null);
  }

  if (!settings) {
    return (
      <Card>
        <p className="text-sm text-muted-foreground">
          {initialError === "not_found" ? t.remnawave_not_found : initialError === "unavailable" ? t.remnawave_unavailable : t.remnawave_fetch_error}
        </p>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <Card>
        <h2 className="text-base font-semibold">{t.remnawave_section_heading}</h2>
        <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.remnawave_section_description}</p>

        <div className="mt-5 rounded-lg border border-border bg-background/40 p-4">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">{t.remnawave_current_label}</span>
            <Badge variant={settings.is_default ? "default" : "accent"}>
              {settings.is_default ? t.remnawave_default_badge : t.remnawave_custom_badge}
            </Badge>
          </div>
          <code className="mt-2 block break-all text-xs text-muted-foreground">{settings.subscription_page_id}</code>
        </div>

        <form ref={formRef} onSubmit={(event) => { event.preventDefault(); handleSave(); }} className="mt-5 space-y-4">
          <div>
            <label htmlFor="remnawave-page-select" className="mb-1.5 block text-sm text-muted-foreground">
              {t.remnawave_page_select_label}
            </label>
            <select
              id="remnawave-page-select"
              value={customUuid.trim() ? CUSTOM_VALUE : selectionValue}
              onChange={(event) => {
                const value = event.target.value;
                setError(null);
                setSaved(false);
                if (value === CUSTOM_VALUE) {
                  setSelectedId("");
                  return;
                }
                setCustomUuid("");
                setSelectedId(value);
              }}
              disabled={pending !== null || pages === null}
              className={`${inputClass()} max-w-xl`}
            >
              <option value="" disabled>{t.remnawave_page_select_placeholder}</option>
              {options.map((page) => (
                <option key={page.uuid} value={page.uuid}>
                  {page.name} · {page.uuid}
                </option>
              ))}
              <option value={CUSTOM_VALUE}>{t.remnawave_custom_uuid_label}</option>
            </select>
            {pages === null && (
              <p className="mt-1 text-xs text-accent-bright">
                {initialError === "unavailable" ? t.remnawave_unavailable : initialError === "not_found" ? t.remnawave_not_found : t.remnawave_pages_error}
              </p>
            )}
            {pages?.length === 0 && <p className="mt-1 text-xs text-muted-foreground">{t.remnawave_no_pages}</p>}
          </div>

          <div className="max-w-xl">
            <label htmlFor="remnawave-custom-uuid" className="mb-1.5 block text-sm text-muted-foreground">
              {t.remnawave_custom_uuid_label}
            </label>
            <input
              id="remnawave-custom-uuid"
              value={customUuid}
              onChange={(event) => {
                setCustomUuid(event.target.value);
                setError(null);
                setSaved(false);
              }}
              placeholder={t.remnawave_custom_uuid_placeholder}
              disabled={pending !== null}
              className={`${inputClass()} font-mono`}
            />
          </div>

          <div className="max-w-xl">
            <label htmlFor="remnawave-url" className="mb-1.5 block text-sm text-muted-foreground">
              {t.remnawave_url_label}
            </label>
            <input
              id="remnawave-url"
              value={remnawaveUrl}
              onChange={(event) => { setRemnawaveUrl(event.target.value); setSaved(false); setError(null); }}
              placeholder={t.remnawave_url_placeholder}
              disabled={pending !== null}
              className={inputClass()}
            />
          </div>

          <div className="max-w-xl">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
              <label htmlFor="remnawave-api-key" className="block text-sm text-muted-foreground">{t.remnawave_api_key_label}</label>
              <span className="text-xs text-muted-foreground">{t.remnawave_api_key_configured_label}: {settings.api_key_configured ? t.remnawave_configured_yes : t.remnawave_configured_no}</span>
            </div>
            <div className="flex items-stretch gap-2">
              <input
                id="remnawave-api-key"
                name="api_key"
                type="password"
                autoComplete="new-password"
                placeholder={settings.api_key_configured ? t.remnawave_secret_replace_placeholder : t.remnawave_secret_unset_placeholder}
                onChange={() => { setApiKeyTouched(true); setError(null); }}
                aria-required={apiKeyRequired}
                aria-describedby={apiKeyRequired ? "remnawave-api-key-required" : undefined}
                disabled={pending !== null}
                className={inputClass()}
              />
              <Can permission="admin.administration.manage">
                <Button type="button" variant="secondary" size="sm" onClick={clearApiKey} disabled={pending !== null || !settings.api_key_configured}>{t.remnawave_clear_secret_button}</Button>
              </Can>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">{t.remnawave_secret_write_only_hint}</p>
            {apiKeyRequired && <p id="remnawave-api-key-required" className="mt-1 text-xs text-accent-bright">{t.remnawave_api_key_required_hint}</p>}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Can permission="admin.administration.manage">
              <Button type="submit" disabled={pending !== null}>{pending === "save" ? t.remnawave_saving : t.remnawave_save_button}</Button>
              <Button type="button" variant="secondary" onClick={() => void save({ subscription_page_id: null }, "reset")} disabled={pending !== null || settings.is_default}>
                {pending === "reset" ? t.remnawave_saving : t.remnawave_reset_button}
              </Button>
            </Can>
            {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} /> {t.remnawave_saved_notice}</span>}
          </div>
          {error && <p className="text-sm text-accent-bright">{error}</p>}
        </form>
      </Card>
    </div>
  );
}
