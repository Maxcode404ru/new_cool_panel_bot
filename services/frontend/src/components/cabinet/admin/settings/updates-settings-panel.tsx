"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, ExternalLink, GitBranch, Layers, Settings2 } from "lucide-react";
import { cloneUpdateSettings } from "@/lib/admin-settings-defaults";
import { resolveAdminSettingsError } from "@/lib/admin-settings-errors";
import { addTouchedWriteOnlyField, stripWriteOnlyFields } from "@/lib/write-only-fields";
import {
  UPDATE_RUNBOOK_REFERENCE,
  isMixedVersionSet,
  normalizeVersionStatus,
  updateErrorCode,
  type VersionStatus,
} from "@/lib/update-status";
import type { AdminUpdateRepository, AdminUpdateSettings } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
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

type UpdatesTranslations = Translations["admin_settings"]["updates"];

const SERVICES = ["frontend", "backend", "bot"] as const;
const PROJECT_REPOSITORY = "MXLXTXFF/ttxvpn";
const PROJECT_BRANCH = "main";
const DEFAULT_CHECK_INTERVAL_HOURS = 24;

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function serviceLabel(t: UpdatesTranslations, service: AdminUpdateRepository["service"]): string {
  return t[`service_${service}` as keyof typeof t] as string;
}

function statusLabel(t: UpdatesTranslations, status: VersionStatus): string {
  return t[`status_${status}` as keyof typeof t] as string;
}

function statusClass(status: VersionStatus): string {
  if (status === "current") return "border-green-500/30 bg-green-500/10 text-green-500";
  if (status === "outdated") return "border-amber-500/30 bg-amber-500/10 text-amber-500";
  return "border-border bg-muted text-muted-foreground";
}

function errorMessage(t: UpdatesTranslations, error: string): string {
  const code = updateErrorCode(error);
  return code ? (t[`error_${code}` as keyof UpdatesTranslations] as string) : t.error_unknown;
}

export function UpdatesSettingsPanel({ active, initialSettings, frontendVersion, lang, t }: UpdatesSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneUpdateSettings(initialSettings, frontendVersion));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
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

  const shared = settings.repositories[0];
  const repository = shared?.repository ?? PROJECT_REPOSITORY;
  const branch = shared?.branch ?? PROJECT_BRANCH;
  const enabled = shared?.enabled ?? true;
  const interval = shared?.check_interval_hours ?? DEFAULT_CHECK_INTERVAL_HOURS;
  const lastCheckedAt = shared?.last_checked_at ?? null;
  const latestReleaseTag = shared?.latest_release_tag ?? null;
  const latestReleaseUrl = shared?.latest_release_url ?? null;
  const lastError = shared?.last_error ?? null;

  function repositoryFor(service: AdminUpdateRepository["service"]): AdminUpdateRepository | undefined {
    return settings.repositories.find((repository) => repository.service === service);
  }

  function serviceStatus(service: AdminUpdateRepository["service"]): VersionStatus {
    if (lastError || !settings.current_versions[service]) return "unknown";
    const status = normalizeVersionStatus(repositoryFor(service)?.version_status);
    if (!latestReleaseTag && status !== "legacy") return "unknown";
    return status;
  }

  const statuses = SERVICES.map(serviceStatus);
  const mixedVersions = isMixedVersionSet(
    statuses,
    SERVICES.map((service) => settings.current_versions[service]),
  );
  const hasLegacy = statuses.includes("legacy");

  function updateShared(patch: { enabled?: boolean; check_interval_hours?: number }) {
    setSettings((current) => ({
      ...current,
      repositories: current.repositories.map((repository) => ({
        ...repository,
        repository: PROJECT_REPOSITORY,
        branch: PROJECT_BRANCH,
        update_command: null,
        enabled: patch.enabled ?? repository.enabled,
        check_interval_hours: patch.check_interval_hours ?? repository.check_interval_hours,
      })),
    }));
    setSaved(false);
    setError(null);
  }

  function repositoriesPayload(): Array<
    Pick<AdminUpdateRepository, "service" | "repository" | "branch" | "enabled" | "check_interval_hours">
  > {
    return SERVICES.map((service) => ({
      service,
      repository: PROJECT_REPOSITORY,
      branch: PROJECT_BRANCH,
      enabled,
      check_interval_hours: interval,
    }));
  }

  async function save() {
    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const payload: Record<string, unknown> = { repositories: repositoriesPayload() };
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

        <div className="rounded-lg border border-border bg-background/40 p-4 space-y-4">
          <div className="flex items-start gap-3">
            <GitBranch size={18} className="mt-0.5 text-accent-bright shrink-0" />
            <div>
              <h3 className="text-sm font-semibold">{panelT.project_heading}</h3>
              <p className="text-xs text-muted-foreground mt-1">{panelT.project_description}</p>
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-[minmax(0,1fr)_140px_160px] gap-3">
            <div>
              <div className="text-xs text-muted-foreground mb-1.5">{panelT.repository_label}</div>
              <div className="rounded-md border border-border bg-background/60 px-3 py-2 text-sm break-all">
                {repository}
              </div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground mb-1.5">{panelT.branch_label}</div>
              <div className="rounded-md border border-border bg-background/60 px-3 py-2 text-sm">
                {branch}
              </div>
            </div>
            <div>
              <label htmlFor="update-check-interval" className="text-xs text-muted-foreground block mb-1.5">
                {panelT.interval_label}
              </label>
              <input
                id="update-check-interval"
                type="number"
                min={1}
                max={168}
                value={interval}
                onChange={(event) => updateShared({ check_interval_hours: Math.min(168, Math.max(1, Number(event.target.value) || 1)) })}
                disabled={pending}
                className={inputClass()}
              />
            </div>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm">{panelT.enabled_label}</span>
            <Switch
              checked={enabled}
              onCheckedChange={(checked) => updateShared({ enabled: checked })}
              disabled={pending}
              ariaLabel={panelT.enabled_label}
            />
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs text-muted-foreground">
          <div>
            {panelT.last_check_label}:{" "}
            <span className={lastCheckedAt ? "text-foreground" : undefined}>
              {lastCheckedAt ? formatDateTime(lastCheckedAt, lang) : panelT.check_not_run}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span>{panelT.latest_release_label}:</span>
            {latestReleaseTag ? (
              latestReleaseUrl ? (
                <a href={latestReleaseUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent-bright hover:underline">
                  {latestReleaseTag}<ExternalLink size={12} />
                </a>
              ) : (
                <span className="text-foreground">{latestReleaseTag}</span>
              )
            ) : (
              <span>{panelT.release_not_published}</span>
            )}
          </div>
        </div>

        {lastError && (
          <div className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-500" role="status">
            <p className="flex items-center gap-2 font-medium">
              <AlertTriangle size={14} className="shrink-0" />
              {panelT.last_error_label}
            </p>
            <p className="mt-1">{errorMessage(panelT, lastError)}</p>
            {!updateErrorCode(lastError) && <code className="mt-1 block break-all opacity-80">{lastError}</code>}
          </div>
        )}

        <p className="mt-4 text-xs text-muted-foreground">
          {panelT.runbook_reference.replace("{path}", UPDATE_RUNBOOK_REFERENCE)}
        </p>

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

      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Layers size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h3 className="text-base font-semibold">{panelT.services_heading}</h3>
            <p className="text-xs text-muted-foreground mt-1">{panelT.services_description}</p>
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          {SERVICES.map((service) => {
            const status = serviceStatus(service);
            return (
              <div key={service} className="rounded-lg border border-border bg-background/40 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs text-muted-foreground">{serviceLabel(panelT, service)}</span>
                  <Badge variant="default" className={statusClass(status)}>{statusLabel(panelT, status)}</Badge>
                </div>
                <div className="mt-2 text-2xl font-bold break-all">{settings.current_versions[service] ?? "—"}</div>
              </div>
            );
          })}
        </div>
        {mixedVersions && (
          <div className="mt-4 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-500" role="status">
            {panelT.mixed_versions_notice}
          </div>
        )}
        {hasLegacy && (
          <p className="mt-3 text-xs text-muted-foreground">{panelT.legacy_lineage_note}</p>
        )}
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
