"use client";

import { useState } from "react";
import { Bell, Check, Ticket } from "lucide-react";
import { categoryLabel } from "@/lib/support";
import { cloneNotificationSettings } from "@/lib/admin-settings-defaults";
import { visibleNotificationEventKeys } from "@/lib/notification-events";
import type { AdminNotificationEventKey, AdminNotificationSettings, AdminTelegramSettings } from "@/lib/api";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { TechnicalBotSettingsPanel } from "@/components/cabinet/admin/settings/technical-bot-settings-panel";

interface NotificationsSettingsPanelProps {
  active: boolean;
  initialSettings: AdminNotificationSettings | null;
  initialTelegramSettings: AdminTelegramSettings | null;
  categories: string[];
  t: Translations["admin_settings"];
  supportT: Translations["admin_support"];
}

const EVENT_LABEL_KEYS: Record<AdminNotificationEventKey, keyof Translations["admin_settings"]["notifications"]> = {
  startup: "event_startup",
  subscription_purchase: "event_subscription_purchase",
  subscription_renewal: "event_subscription_renewal",
  trial_activated: "event_trial_activated",
  balance_topup: "event_balance_topup",
  ticket_created: "event_ticket_created",
  ticket_followup: "event_ticket_followup",
  ticket_sla: "event_ticket_sla",
  payment_failed: "event_payment_failed",
  payment_dispute: "event_payment_dispute",
};

const DEFAULT_CATEGORIES = ["technical", "billing", "other", "security", "partnership", "idea"];

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function SenderBotNotice({ settings, t }: { settings: AdminNotificationSettings; t: Translations["admin_settings"]["notifications"] }) {
  const username = settings.sender_bot.username?.trim().replace(/^@+/, "");
  const botLabel = username ? `@${username}` : t.sender_bot_unknown_label;
  const chatHint = username
    ? t.sender_bot_chat_hint.replace("{username}", botLabel)
    : t.sender_bot_unknown_hint;

  return (
    <div role="note" className="mb-5 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs">
      <p className="text-foreground">
        <span className="font-medium">{t.sender_bot_heading}:</span> {botLabel}
      </p>
      <p className="mt-1 text-muted-foreground">{chatHint}</p>
  </div>
  );
}

export function NotificationsSettingsPanel({ active, initialSettings, initialTelegramSettings, categories, t, supportT }: NotificationsSettingsPanelProps) {
  const [settings, setSettings] = useState(() => cloneNotificationSettings(initialSettings));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ticketCategories = categories.length > 0 ? categories : DEFAULT_CATEGORIES;
  const panelT = t.notifications;

  function update<K extends keyof AdminNotificationSettings>(key: K, value: AdminNotificationSettings[K]) {
    setSettings((current) => ({ ...current, [key]: value }));
    setSaved(false);
    setError(null);
  }

  function updateEvent(key: AdminNotificationEventKey, value: boolean) {
    update("events", { ...settings.events, [key]: value });
  }

  function updateTicket<K extends keyof AdminNotificationSettings["ticket"]>(
    key: K,
    value: AdminNotificationSettings["ticket"][K]
  ) {
    update("ticket", { ...settings.ticket, [key]: value });
  }

  function updateCategoryChat(category: string, value: string) {
    updateTicket("category_chats", { ...settings.ticket.category_chats, [category]: value || null });
  }

  async function save() {
    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const payload = {
        notification_chat: settings.notification_chat,
        error_chat: settings.error_chat,
        timezone: settings.timezone,
        events: settings.events,
        ticket: settings.ticket,
      };
      const response = await fetch("/api/cabinet/admin/settings/notifications", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
      setSettings(cloneNotificationSettings(body as AdminNotificationSettings));
      setSaved(true);
    } catch {
      setError(t.common.save_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <TechnicalBotSettingsPanel active={active} initialSettings={initialTelegramSettings} t={panelT} />
      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Bell size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{panelT.description}</p>
          </div>
        </div>

        <SenderBotNotice settings={settings} t={panelT} />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="notification-chat" className="text-sm text-muted-foreground block mb-1.5">
              {panelT.notification_chat_label}
            </label>
            <input
              id="notification-chat"
              value={settings.notification_chat ?? ""}
              onChange={(event) => update("notification_chat", event.target.value || null)}
              placeholder={panelT.chat_placeholder}
              disabled={pending}
              className={inputClass()}
            />
            <p className="text-xs text-muted-foreground mt-1">{panelT.chat_hint}</p>
          </div>
          <div>
            <label htmlFor="error-chat" className="text-sm text-muted-foreground block mb-1.5">
              {panelT.error_chat_label}
            </label>
            <input
              id="error-chat"
              value={settings.error_chat ?? ""}
              onChange={(event) => update("error_chat", event.target.value || null)}
              placeholder={panelT.chat_placeholder}
              disabled={pending}
              className={inputClass()}
            />
          </div>
          <div>
            <label htmlFor="notification-timezone" className="text-sm text-muted-foreground block mb-1.5">
              {panelT.timezone_label}
            </label>
            <input
              id="notification-timezone"
              value={settings.timezone}
              onChange={(event) => update("timezone", event.target.value)}
              placeholder="Europe/Moscow"
              disabled={pending}
              className={inputClass()}
            />
          </div>
        </div>
      </Card>

      <Card>
        <h3 className="text-base font-semibold mb-1">{panelT.events_heading}</h3>
        <p className="text-xs text-muted-foreground mb-4">{panelT.events_description}</p>
        <div className="divide-y divide-border">
          {visibleNotificationEventKeys(settings.events).map((key) => (
            <div key={key} className="flex items-center justify-between gap-4 py-3 first:pt-0 last:pb-0">
              <span className="text-sm">{panelT[EVENT_LABEL_KEYS[key]]}</span>
              <Switch
                checked={settings.events[key] ?? false}
                onCheckedChange={(checked) => updateEvent(key, checked)}
                disabled={pending}
                ariaLabel={panelT[EVENT_LABEL_KEYS[key]]}
              />
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <div className="flex items-start gap-3 mb-5">
          <Ticket size={20} className="mt-0.5 text-accent-bright shrink-0" />
          <div>
            <h3 className="text-base font-semibold">{panelT.ticket_heading}</h3>
            <p className="text-xs text-muted-foreground mt-1">{panelT.ticket_description}</p>
          </div>
        </div>
        <SenderBotNotice settings={settings} t={panelT} />
        <div className="space-y-4">
          <div>
            <label htmlFor="ticket-main-chat" className="text-sm text-muted-foreground block mb-1.5">
              {panelT.main_chat_label}
            </label>
            <input
              id="ticket-main-chat"
              value={settings.ticket.main_chat ?? ""}
              onChange={(event) => updateTicket("main_chat", event.target.value || null)}
              placeholder={panelT.chat_placeholder}
              disabled={pending}
              className={inputClass()}
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {ticketCategories.map((category) => (
              <div key={category}>
                <label htmlFor={`ticket-chat-${category}`} className="text-sm text-muted-foreground block mb-1.5">
                  {panelT.category_chat_label.replace("{category}", categoryLabel(supportT, category))}
                </label>
                <input
                  id={`ticket-chat-${category}`}
                  value={settings.ticket.category_chats[category] ?? ""}
                  onChange={(event) => updateCategoryChat(category, event.target.value)}
                  placeholder={panelT.chat_placeholder}
                  disabled={pending}
                  className={inputClass()}
                />
              </div>
            ))}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="ticket-followup-delay" className="text-sm text-muted-foreground block mb-1.5">
                {panelT.followup_delay_label}
              </label>
              <input
                id="ticket-followup-delay"
                type="number"
                min={0}
                max={1440}
                value={settings.ticket.followup_delay_minutes}
                onChange={(event) => updateTicket("followup_delay_minutes", Math.max(0, Number(event.target.value) || 0))}
                disabled={pending}
                className={inputClass()}
              />
              <p className="text-xs text-muted-foreground mt-1">{panelT.followup_delay_hint}</p>
            </div>
            <div>
              <label htmlFor="ticket-sla-hours" className="text-sm text-muted-foreground block mb-1.5">
                {panelT.sla_hours_label}
              </label>
              <input
                id="ticket-sla-hours"
                type="number"
                min={1}
                max={720}
                value={settings.ticket.sla_hours}
                onChange={(event) => updateTicket("sla_hours", Math.max(1, Number(event.target.value) || 1))}
                disabled={pending || !settings.ticket.sla_enabled}
                className={inputClass()}
              />
            </div>
          </div>
          <div className="flex items-center justify-between gap-4 text-sm">
            <span>{panelT.sla_enabled_label}</span>
            <Switch
              checked={settings.ticket.sla_enabled}
              onCheckedChange={(checked) => updateTicket("sla_enabled", checked)}
              disabled={pending}
              ariaLabel={panelT.sla_enabled_label}
            />
          </div>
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
