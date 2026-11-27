"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ExternalLink, GitBranch, Settings2 } from "lucide-react";
import { cloneUpdateSettings } from "@/lib/admin-settings-defaults";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import type { AdminUpdateRepository, AdminUpdateSettings } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

interface UpdatesSettingsPanelProps {
  active: boolean;
  initialSettings: AdminUpdateSettings | null;
  frontendVersion: string;
  lang: Locale;
  t: Translations["admin_settings"];
}

const SERVICES = ["frontend", "backend", "bot"] as const;

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function serviceLabel(t: Translations["admin_settings"]["updates"], service: AdminUpdateRepository["service"]): string {
  return t[`service_${service}` as keyof typeof t] as string;
}

export function UpdatesSettingsPanel({ active, initialSettings, frontendVersion, lang, t }: UpdatesSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneUpdateSettings(initialSettings, frontendVersion));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [copiedService, setCopiedService] = useState<string | null>(null);
  const [tokenTouched, setTokenTouched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tokenFormRef = useRef<HTMLFormElement>(null);
  const panelT = t.updates;

  useEffect(() => {
    if (!active) {
      tokenFormRef.current?.reset();
      setTokenTouched(false);
    }
  }, [active]);

  function updateRepository(service: AdminUpdateRepository["service"], patch: Partial<AdminUpdateRepository>) {
    setSettings((current) => ({
      ...current,
      repositories: current.repositories.map((repository) =>
        repository.service === service ? { ...repository, ...patch } : repository
      ),
    }));
    setSaved(false);
    setError(null);
  }

  function repositoryFor(service: AdminUpdateRepository["service"]): AdminUpdateRepository {
    return settings.repositories.find((repository) => repository.service === service) ?? {
      service,
      repository: "",
      branch: "main",
      enabled: true,
      check_interval_hours: 24,
      last_checked_at: null,
      last_release_tag: null,
      last_release_url: null,
      latest_release_tag: null,
      latest_release_url: null,
      update_available: false,
      update_command: null,
    };
  }

  async function copyCommand(repository: AdminUpdateRepository) {
    if (!repository.update_command) return;
    await navigator.clipboard.writeText(repository.update_command);
    setCopiedService(repository.service);
    window.setTimeout(() => setCopiedService((current) => current === repository.service ? null : current), 2000);
  }

  async function save() {
    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const payload: Record<string, unknown> = { repositories: settings.repositories };
      const formValue = tokenFormRef.current
        ? new FormData(tokenFormRef.current).get("github_api_token")
        : null;
      addTouchedWriteOnlyField(
        payload,
        "github_api_token",
        typeof formValue === "string" ? formValue : "",
        tokenTouched,
      );
      const response = await fetch("/api/cabinet/admin/settings/updates", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        setError(resolveAdminSettingsError(response.status, body?.detail ?? body?.error, {
          fallback: t.common.save_error,
          validation: panelT.validation_error,
          notFound: panelT.not_found_error,
          conflict: panelT.conflict_error,
          unavailable: panelT.unavailable_error,
        }));
        return;
      }
      setSettings(cloneUpdateSettings(stripWriteOnlyFields(body) as AdminUpdateSettings, frontendVersion));
      setSaved(true);
    } catch {
      setError(panelT.unavailable_error);
    } finally {
      tokenFormRef.current?.reset();
      setTokenTouched(false);
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Settings2 size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{panelT.description}</p>
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          {SERVICES.map((service) => (
            <div key={service} className="rounded-lg border border-border bg-background/40 p-4">
              <div className="text-xs text-muted-foreground mb-1">{serviceLabel(panelT, service)}</div>
              <div className="text-2xl font-bold break-all">{settings.current_versions[service] ?? "—"}</div>
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <div className="flex items-start gap-3 mb-5">
          <GitBranch size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h3 className="text-base font-semibold">{panelT.repositories_heading}</h3>
            <p className="text-xs text-muted-foreground mt-1">{panelT.repositories_description}</p>
          </div>
        </div>
        <div className="space-y-4">
          {SERVICES.map((service) => {
            const repository = repositoryFor(service);
            return (
              <div key={service} className="rounded-lg border border-border bg-background/40 p-4 space-y-4">
                <div className="flex items-center justify-between gap-3">
                  <h4 className="text-sm font-semibold">{serviceLabel(panelT, service)}</h4>
                  <div className="inline-flex items-center gap-2 text-xs text-muted-foreground">
                    <span>{panelT.enabled_label}</span>
                    <Switch
                      checked={repository.enabled}
                      onCheckedChange={(checked) => updateRepository(service, { enabled: checked })}
                      disabled={pending}
                      ariaLabel={`${serviceLabel(panelT, service)}: ${panelT.enabled_label}`}
                    />
                  </div>
                </div>
                <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_180px_160px] gap-3">
                  <div>
                    <label htmlFor={`update-repository-${service}`} className="text-xs text-muted-foreground block mb-1.5">
                      {panelT.repository_label}
                    </label>
                    <input
                      id={`update-repository-${service}`}
                      value={repository.repository}
                      onChange={(event) => updateRepository(service, { repository: event.target.value })}
                      placeholder="MXLXTXFF/ttxvpn-frontend"
                      disabled={pending}
                      className={inputClass()}
                    />
                  </div>
                  <div>
                    <label htmlFor={`update-branch-${service}`} className="text-xs text-muted-foreground block mb-1.5">
                      {panelT.branch_label}
                    </label>
                    <input
                      id={`update-branch-${service}`}
                      value={repository.branch}
                      onChange={(event) => updateRepository(service, { branch: event.target.value })}
                      disabled={pending}
                      className={inputClass()}
                    />
                  </div>
                  <div>
                    <label htmlFor={`update-interval-${service}`} className="text-xs text-muted-foreground block mb-1.5">
                      {panelT.interval_label}
                    </label>
                    <input
                      id={`update-interval-${service}`}
                      type="number"
                      min={1}
                      max={168}
                      value={repository.check_interval_hours}
                      onChange={(event) => updateRepository(service, { check_interval_hours: Math.max(1, Number(event.target.value) || 1) })}
                      disabled={pending}
                      className={inputClass()}
                    />
                  </div>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-muted-foreground">
                  <div>
                    {panelT.last_check_label}: {repository.last_checked_at ? formatDateTime(repository.last_checked_at, lang) : "—"}
                  </div>
                  <div className={repository.update_available ? "text-accent-bright" : "text-green-500"}>
                    {repository.update_available ? panelT.update_available : panelT.up_to_date}
                  </div>
                </div>
                {(repository.latest_release_tag || repository.latest_release_url) && (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="text-muted-foreground">{panelT.latest_release_label}:</span>
                    {repository.latest_release_url ? (
                      <a href={repository.latest_release_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent-bright hover:underline">
                        {repository.latest_release_tag ?? "—"}<ExternalLink size={12} />
                      </a>
                    ) : <span>{repository.latest_release_tag}</span>}
                  </div>
                )}
                {repository.update_command ? (
                  <div>
                    <div className="text-xs text-muted-foreground mb-1.5">{panelT.command_label}</div>
                    <div className="flex items-stretch gap-2">
                      <code className="min-w-0 flex-1 overflow-x-auto rounded-md border border-border bg-background/60 px-3 py-2 text-xs whitespace-nowrap">
                        {repository.update_command}
                      </code>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => void copyCommand(repository)}
                      >
                        {copiedService === repository.service ? panelT.copied_label : panelT.copy_command_button}
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p className="text-xs text-muted-foreground">{panelT.no_command}</p>
                )}
              </div>
            );
          })}
        </div>

        <div className="mt-5 rounded-lg border border-border bg-background/40 p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold">{panelT.github_token_heading}</h3>
              <p className="mt-1 text-xs text-muted-foreground">{panelT.github_token_description}</p>
            </div>
            <span className="text-xs text-muted-foreground">
              {panelT.github_token_configured_label}: {settings.github_api_token_configured ? panelT.configured_yes : panelT.configured_no}
            </span>
          </div>
          <form ref={tokenFormRef} onSubmit={(event) => { event.preventDefault(); void save(); }} className="mt-4 space-y-3">
            <div>
              <label htmlFor="github-api-token" className="text-xs text-muted-foreground block mb-1.5">
                {panelT.github_token_label}
              </label>
              <input
                id="github-api-token"
                name="github_api_token"
                type="password"
                autoComplete="new-password"
                placeholder={settings.github_api_token_configured ? panelT.secret_replace_placeholder : panelT.secret_unset_placeholder}
                onChange={() => setTokenTouched(true)}
                disabled={pending}
                className={inputClass()}
              />
              <p className="mt-1 text-xs text-muted-foreground">{panelT.secret_write_only_hint}</p>
            </div>
            <Button type="button" variant="secondary" onClick={() => { tokenFormRef.current?.reset(); setTokenTouched(true); setSaved(false); }} disabled={pending || !settings.github_api_token_configured}>
              {panelT.clear_secret_button}
            </Button>
          </form>
        </div>
      </Card>

      <div className="flex items-center gap-3">
        <Button type="button" onClick={() => void save()} disabled={pending}>
          {pending ? t.common.saving : t.common.save_button}
        </Button>
        {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.common.saved_notice}</span>}
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </div>
    </div>
  );
}
