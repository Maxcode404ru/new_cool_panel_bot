"use client";

import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import type { AdminRateLimitClientType, AdminRateLimitIdentity, AdminRateLimitRule, AdminRateLimitWindow } from "@/lib/api";
import type { Translations } from "@/lib/i18n";

interface RateLimitRuleSettingsModalProps {
  rule: AdminRateLimitRule;
  t: Translations["admin_settings"]["rate_limits"];
  saveError: string;
  closeLabel: string;
  saveLabel: string;
  savingLabel: string;
  onClose: () => void;
  onSave: (rule: AdminRateLimitRule) => Promise<boolean>;
}

interface RateLimitGlobalSettingsModalProps {
  global: AdminRateLimitWindow;
  t: Translations["admin_settings"]["rate_limits"];
  saveError: string;
  closeLabel: string;
  saveLabel: string;
  savingLabel: string;
  onClose: () => void;
  onSave: (global: AdminRateLimitWindow) => Promise<boolean>;
}

const CLIENT_TYPES: AdminRateLimitClientType[] = ["frontend", "bot", "both"];
const IDENTITY_TYPES: AdminRateLimitIdentity[] = ["ip", "user", "user_and_ip"];

function inputClass(): string {
  return "w-full h-10 bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function boundedNumber(value: string, min: number, max: number): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return min;
  return Math.min(max, Math.max(min, Math.floor(parsed)));
}

function ruleLabel(t: Translations["admin_settings"]["rate_limits"], key: AdminRateLimitRule["key"]): string {
  return t[`rule_${key}` as keyof typeof t] as string;
}

function identityLabel(
  t: Translations["admin_settings"]["rate_limits"],
  identity: AdminRateLimitIdentity
): string {
  return t[`identity_${identity}` as keyof typeof t] as string;
}

export function RateLimitRuleSettingsModal({
  rule,
  t,
  saveError,
  closeLabel,
  saveLabel,
  savingLabel,
  onClose,
  onSave,
}: RateLimitRuleSettingsModalProps) {
  const [draft, setDraft] = useState(rule);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dirty =
    draft.enabled !== rule.enabled ||
    draft.identity !== rule.identity ||
    draft.window_seconds !== rule.window_seconds ||
    draft.requests !== rule.requests ||
    draft.burst !== rule.burst ||
    draft.client_types !== rule.client_types;

  function update(patch: Partial<AdminRateLimitRule>) {
    setDraft((current) => ({ ...current, ...patch }));
    setError(null);
  }

  async function save() {
    setSaving(true);
    setError(null);
    const success = await onSave(draft);
    setSaving(false);
    if (success) {
      onClose();
      return;
    }
    setError(saveError);
  }

  return (
    <Modal
      onClose={onClose}
      closeLabel={closeLabel}
      width="md"
      dismissible={!saving}
      labelledBy="rate-limit-rule-settings-heading"
      panelClassName="max-h-[calc(100vh-2rem)] overflow-y-auto p-4 sm:p-5"
    >
      <h2 id="rate-limit-rule-settings-heading" className="pr-10 text-base font-semibold">
        {t.configure_heading}: {ruleLabel(t, rule.key)}
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">{t.configure_description}</p>

      <div className="mt-5 flex items-center justify-between gap-4 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-sm">
        <span>{t.rule_enabled_label}</span>
        <Switch
          checked={draft.enabled}
          onCheckedChange={(enabled) => update({ enabled })}
          disabled={saving}
          ariaLabel={t.rule_enabled_label}
        />
      </div>

      <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <LimitInput
          id={`rate-modal-${rule.key}-window`}
          label={t.window_seconds_label}
          value={draft.window_seconds}
          onChange={(value) => update({ window_seconds: boundedNumber(value, 1, 3600) })}
          disabled={saving}
        />
        <LimitInput
          id={`rate-modal-${rule.key}-requests`}
          label={t.requests_label}
          value={draft.requests}
          onChange={(value) => update({ requests: boundedNumber(value, 1, 100000) })}
          disabled={saving}
        />
        <LimitInput
          id={`rate-modal-${rule.key}-burst`}
          label={t.burst_label}
          value={draft.burst}
          onChange={(value) => update({ burst: boundedNumber(value, 1, 10000) })}
          disabled={saving}
        />
        <SelectInput
          id={`rate-modal-${rule.key}-identity`}
          label={t.identity_label}
          value={draft.identity}
          onChange={(value) => update({ identity: value as AdminRateLimitIdentity })}
          options={IDENTITY_TYPES.map((identity) => ({ value: identity, label: identityLabel(t, identity) }))}
          disabled={saving}
        />
        <SelectInput
          id={`rate-modal-${rule.key}-clients`}
          label={t.client_type_label}
          value={draft.client_types}
          onChange={(value) => update({ client_types: value as AdminRateLimitClientType })}
          options={CLIENT_TYPES.map((type) => ({
            value: type,
            label: t[`client_${type}` as keyof typeof t] as string,
          }))}
          disabled={saving}
        />
      </div>

      <div className="mt-5 flex flex-wrap items-center gap-3">
        <Button type="button" variant="secondary" onClick={onClose} disabled={saving}>
          {closeLabel}
        </Button>
        <Button type="button" onClick={() => void save()} disabled={saving || !dirty}>
          {saving ? savingLabel : saveLabel}
        </Button>
        {error && <p className="basis-full text-sm text-accent-bright">{error}</p>}
      </div>
    </Modal>
  );
}

export function RateLimitGlobalSettingsModal({
  global,
  t,
  saveError,
  closeLabel,
  saveLabel,
  savingLabel,
  onClose,
  onSave,
}: RateLimitGlobalSettingsModalProps) {
  const [draft, setDraft] = useState(global);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dirty =
    draft.window_seconds !== global.window_seconds ||
    draft.requests !== global.requests ||
    draft.burst !== global.burst;

  function update(patch: Partial<AdminRateLimitWindow>) {
    setDraft((current) => ({ ...current, ...patch }));
    setError(null);
  }

  async function save() {
    setSaving(true);
    setError(null);
    const success = await onSave(draft);
    setSaving(false);
    if (success) {
      onClose();
      return;
    }
    setError(saveError);
  }

  return (
    <Modal
      onClose={onClose}
      closeLabel={closeLabel}
      width="md"
      dismissible={!saving}
      labelledBy="rate-limit-global-settings-heading"
      panelClassName="max-h-[calc(100vh-2rem)] overflow-y-auto p-4 sm:p-5"
    >
      <h2 id="rate-limit-global-settings-heading" className="pr-10 text-base font-semibold">
        {t.global_configure_heading}
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">{t.global_configure_description}</p>

      <div className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <LimitInput
          id="rate-global-modal-window"
          label={t.window_seconds_label}
          value={draft.window_seconds}
          onChange={(value) => update({ window_seconds: boundedNumber(value, 1, 3600) })}
          disabled={saving}
        />
        <LimitInput
          id="rate-global-modal-requests"
          label={t.requests_label}
          value={draft.requests}
          onChange={(value) => update({ requests: boundedNumber(value, 1, 100000) })}
          disabled={saving}
        />
        <LimitInput
          id="rate-global-modal-burst"
          label={t.burst_label}
          value={draft.burst}
          onChange={(value) => update({ burst: boundedNumber(value, 1, 10000) })}
          disabled={saving}
        />
      </div>

      <div className="mt-5 flex flex-wrap items-center gap-3">
        <Button type="button" variant="secondary" onClick={onClose} disabled={saving}>
          {closeLabel}
        </Button>
        <Button type="button" onClick={() => void save()} disabled={saving || !dirty}>
          {saving ? savingLabel : saveLabel}
        </Button>
        {error && <p className="basis-full text-sm text-accent-bright">{error}</p>}
      </div>
    </Modal>
  );
}

function LimitInput({
  id,
  label,
  value,
  onChange,
  disabled,
}: {
  id: string;
  label: string;
  value: number;
  onChange: (value: string) => void;
  disabled: boolean;
}) {
  return (
    <div className="flex min-w-0 flex-col">
      <label htmlFor={id} className="text-xs leading-4 text-muted-foreground block mb-1.5">
        {label}
      </label>
      <input
        id={id}
        type="number"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        className={inputClass()}
      />
    </div>
  );
}

function SelectInput({
  id,
  label,
  value,
  onChange,
  options,
  disabled,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  disabled: boolean;
}) {
  return (
    <div className="flex min-w-0 flex-col">
      <label htmlFor={id} className="text-xs leading-4 text-muted-foreground block mb-1.5">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        className={inputClass()}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}
