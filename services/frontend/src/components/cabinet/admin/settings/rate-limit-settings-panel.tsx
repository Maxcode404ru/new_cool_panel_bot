"use client";

import { useState } from "react";
import { Check, Gauge } from "lucide-react";
import { cloneRateLimitSettings } from "@/lib/admin-settings-defaults";
import type { AdminRateLimitIdentity, AdminRateLimitRule, AdminRateLimitRuleKey, AdminRateLimitSettings } from "@/lib/api";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { ModalPresence } from "@/components/ui/modal-motion";
import {
  RateLimitGlobalSettingsModal,
  RateLimitRuleSettingsModal,
} from "@/components/cabinet/admin/settings/rate-limit-rule-settings-modal";

interface RateLimitSettingsPanelProps {
  initialSettings: AdminRateLimitSettings | null;
  t: Translations["admin_settings"];
}

interface RateLimitRuleGroup {
  key: string;
  labelKey: keyof Translations["admin_settings"]["rate_limits"];
  ruleKeys: AdminRateLimitRuleKey[];
}

const RULE_GROUPS: RateLimitRuleGroup[] = [
  {
    key: "access",
    labelKey: "group_access",
    ruleKeys: ["public", "auth", "telegram_login"],
  },
  {
    key: "cabinet",
    labelKey: "group_cabinet",
    ruleKeys: ["cabinet_read", "cabinet_write"],
  },
  {
    key: "user_operations",
    labelKey: "group_user_operations",
    ruleKeys: ["payments", "promotions", "referrals", "support"],
  },
  {
    key: "administration",
    labelKey: "group_administration",
    ruleKeys: ["admin", "sse"],
  },
];

function ruleLabel(t: Translations["admin_settings"]["rate_limits"], key: AdminRateLimitRuleKey): string {
  return t[`rule_${key}` as keyof typeof t] as string;
}

function identityLabel(t: Translations["admin_settings"]["rate_limits"], identity: AdminRateLimitIdentity): string {
  return t[`identity_${identity}` as keyof typeof t] as string;
}

export function RateLimitSettingsPanel({ initialSettings, t }: RateLimitSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneRateLimitSettings(initialSettings));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [globalSettingsOpen, setGlobalSettingsOpen] = useState(false);
  const [configuredRuleKey, setConfiguredRuleKey] = useState<AdminRateLimitRuleKey | null>(null);
  const panelT = t.rate_limits;
  const configuredRule = configuredRuleKey
    ? settings.rules.find((rule) => rule.key === configuredRuleKey) ?? null
    : null;

  async function save() {
    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/settings/rate-limits", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
      setSettings(cloneRateLimitSettings(body as AdminRateLimitSettings));
      setSaved(true);
    } catch {
      setError(t.common.save_error);
    } finally {
      setPending(false);
    }
  }

  async function saveRule(rule: AdminRateLimitRule): Promise<boolean> {
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/settings/rate-limits", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...settings,
          rules: settings.rules.map((current) => current.key === rule.key ? rule : current),
        }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
      setSettings(cloneRateLimitSettings(body as AdminRateLimitSettings));
      setSaved(true);
      return true;
    } catch {
      setError(t.common.save_error);
      return false;
    }
  }

  async function saveGlobal(global: AdminRateLimitSettings["global"]): Promise<boolean> {
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/settings/rate-limits", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...settings, global }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
      setSettings(cloneRateLimitSettings(body as AdminRateLimitSettings));
      setSaved(true);
      return true;
    } catch {
      setError(t.common.save_error);
      return false;
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Gauge size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{panelT.description}</p>
          </div>
        </div>
        <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-sm mb-5">
          <span>{panelT.enabled_label}</span>
          <Switch
            checked={settings.enabled}
            onCheckedChange={(checked) => {
              setSettings((current) => ({ ...current, enabled: checked }));
              setSaved(false);
              setError(null);
            }}
            disabled={pending}
            ariaLabel={panelT.enabled_label}
          />
        </div>

        <div className="mb-4 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-base font-semibold mb-1">{panelT.global_heading}</h3>
            <p className="text-xs text-muted-foreground">{panelT.global_description}</p>
            <p className="mt-1 text-xs text-muted-foreground">
              <span className="text-foreground">{panelT.global_scope_label}:</span> {panelT.global_scope_description}
            </p>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="xs"
            onClick={() => setGlobalSettingsOpen(true)}
            disabled={pending}
          >
            {panelT.configure_button}
          </Button>
        </div>
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <StaticRuleField label={panelT.window_seconds_label} value={settings.global.window_seconds} />
          <StaticRuleField label={panelT.requests_label} value={settings.global.requests} />
          <StaticRuleField label={panelT.burst_label} value={settings.global.burst} />
        </dl>
      </Card>

      <Card>
        <h3 className="text-base font-semibold mb-1">{panelT.rules_heading}</h3>
        <p className="text-xs text-muted-foreground mb-1">{panelT.rules_description}</p>
        <p className="text-xs text-muted-foreground mb-3">{panelT.identity_description}</p>
        <div className="space-y-5">
          {RULE_GROUPS.map((group) => {
            const rules = group.ruleKeys
              .map((key) => settings.rules.find((rule) => rule.key === key))
              .filter((rule): rule is AdminRateLimitRule => rule !== undefined);

            return (
              <section key={group.key} className="space-y-3">
                <div className="flex items-center gap-3">
                  <h4 className="text-sm font-semibold">{panelT[group.labelKey] as string}</h4>
                  <div className="h-px flex-1 bg-border" aria-hidden="true" />
                </div>
                <div className="space-y-3">
                  {rules.map((rule) => (
                    <div key={rule.key} className="flex min-h-40 flex-col rounded-lg border border-border bg-background/40 p-4">
                      <div className="flex min-h-10 items-center justify-between gap-3 mb-4">
                        <div className="flex min-w-0 items-center gap-2">
                          <span
                            className={`h-2 w-2 shrink-0 rounded-full ${rule.enabled ? "bg-green-500" : "bg-accent-bright"}`}
                            aria-hidden="true"
                          />
                          <h5 className="text-sm font-semibold">{ruleLabel(panelT, rule.key)}</h5>
                        </div>
                        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
                          <span className={`text-xs ${rule.enabled ? "text-green-500" : "text-accent-bright"}`}>
                            {rule.enabled ? panelT.rule_state_enabled : panelT.rule_state_disabled}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {panelT.rule_scope_label}: {identityLabel(panelT, rule.identity)}
                          </span>
                          <Button
                            type="button"
                            variant="secondary"
                            size="xs"
                            onClick={() => setConfiguredRuleKey(rule.key)}
                          >
                            {panelT.configure_button}
                          </Button>
                        </div>
                      </div>
                      <dl className="grid flex-1 grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                        <StaticRuleField label={panelT.window_seconds_label} value={rule.window_seconds} />
                        <StaticRuleField label={panelT.requests_label} value={rule.requests} />
                        <StaticRuleField label={panelT.burst_label} value={rule.burst} />
                        <StaticRuleField label={panelT.identity_label} value={identityLabel(panelT, rule.identity)} />
                        <StaticRuleField
                          label={panelT.client_type_label}
                          value={panelT[`client_${rule.client_types}` as keyof typeof panelT] as string}
                        />
                      </dl>
                    </div>
                  ))}
                </div>
              </section>
            );
          })}
        </div>
        <p className="mt-4 border-t border-border pt-3 text-xs text-muted-foreground">{panelT.future_features_hint}</p>
      </Card>

      <div className="flex items-center gap-3">
        <Button type="button" onClick={() => void save()} disabled={pending}>
          {pending ? t.common.saving : t.common.save_button}
        </Button>
        {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.common.saved_notice}</span>}
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </div>

      <ModalPresence>
        {globalSettingsOpen && (
          <RateLimitGlobalSettingsModal
            global={settings.global}
            t={panelT}
            saveError={t.common.save_error}
            closeLabel={panelT.modal_close_button}
            saveLabel={t.common.save_button}
            savingLabel={t.common.saving}
            onClose={() => setGlobalSettingsOpen(false)}
            onSave={saveGlobal}
          />
        )}
        {configuredRule && (
          <RateLimitRuleSettingsModal
            key={configuredRule.key}
            rule={configuredRule}
            t={panelT}
            saveError={t.common.save_error}
            closeLabel={panelT.modal_close_button}
            saveLabel={t.common.save_button}
            savingLabel={t.common.saving}
            onClose={() => setConfiguredRuleKey(null)}
            onSave={saveRule}
          />
        )}
      </ModalPresence>
    </div>
  );
}

function StaticRuleField({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs leading-4 text-muted-foreground">{label}</dt>
      <dd className="mt-1 break-words text-sm text-foreground">{value}</dd>
    </div>
  );
}
