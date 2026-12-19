"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { formatDateTime, formatRub, formatBytes, formatDate } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminUserDetail, AdminPrivilege, AdminCampaign } from "@/lib/api";
import { BanUserModal } from "@/components/cabinet/admin/users/detail/ban-user-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { formatAdminUserDisplayName, formatAdminUserIdentity } from "@/lib/admin-user-display";
import { subscriptionFreeze } from "@/lib/subscription-display";
import { FrozenSubscriptionDetails } from "@/components/cabinet/admin/users/detail/frozen-subscription-details";
import { AdminUserStatusIndicator } from "@/components/cabinet/admin/users/user-status-indicators";
import { Can, useAdminPermission } from "@/components/cabinet/admin/admin-permissions-provider";

interface InfoTabProps {
  user: AdminUserDetail;
  lang: Locale;
  t: Translations["admin_users"];
  isSelf: boolean;
  privileges: AdminPrivilege[] | null;
  campaigns: AdminCampaign[] | null;
}

export function InfoTab({ user, lang, t, isSelf, privileges, campaigns }: InfoTabProps) {
  const router = useRouter();
  const canManage = useAdminPermission("admin.database.manage");
  const [current, setCurrent] = useState(user);
  const currentFreeze = subscriptionFreeze(current);
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [banModalOpen, setBanModalOpen] = useState(false);

  const displayName = formatAdminUserDisplayName(current);

  async function submitBan(reason: string, until: string) {
    setPending("ban");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}/ban`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ banned: true, reason: reason || null, until: until || null }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail === "cannot_ban_owner" ? "owner" : "ban_failed");
      }
      setCurrent(await res.json());
      setBanModalOpen(false);
    } catch (err) {
      setError(err instanceof Error && err.message === "owner" ? t.detail_ban_owner_error : t.detail_action_error);
    } finally {
      setPending(null);
    }
  }

  async function unban() {
    setPending("ban");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}/ban`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ banned: false }),
      });
      if (!res.ok) throw new Error("unban failed");
      setCurrent(await res.json());
    } catch {
      setError(t.detail_action_error);
    } finally {
      setPending(null);
    }
  }

  async function deleteUser() {
    if (!window.confirm(t.detail_delete_confirm)) return;
    setPending("delete");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("delete failed");
      router.push("/admin/database/users");
    } catch {
      setError(t.detail_action_error);
      setPending(null);
    }
  }

  async function regenerateLink() {
    setPending("regen");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}/subscription/regenerate-link`, {
        method: "POST",
      });
      if (!res.ok) throw new Error("regen failed");
      router.refresh();
    } catch {
      setError(t.detail_action_error);
    } finally {
      setPending(null);
    }
  }

  async function assignPrivilege(privilegeId: number) {
    setPending("privilege");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}/privilege`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ privilege_id: privilegeId }),
      });
      if (!res.ok) throw new Error("assign failed");
      setCurrent(await res.json());
    } catch {
      setError(t.detail_assign_error);
    } finally {
      setPending(null);
    }
  }

  async function assignCampaign(campaignId: number | null) {
    setPending("campaign");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}/campaign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ campaign_id: campaignId }),
      });
      if (!res.ok) throw new Error("assign failed");
      setCurrent(await res.json());
    } catch {
      setError(t.detail_assign_error);
    } finally {
      setPending(null);
    }
  }

  async function resetTrial() {
    if (!window.confirm(t.detail_trial_reset_confirm)) return;
    setPending("trial");
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/users/${current.id}/trial-reset`, { method: "POST" });
      if (!res.ok) throw new Error("reset failed");
      setCurrent(await res.json());
    } catch {
      setError(t.detail_action_error);
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <AdminUserStatusIndicator
          user={current}
          labels={{
            active: t.detail_status_active,
            banned: t.detail_status_banned,
            traitor: t.detail_status_traitor,
          }}
        />
      </Card>

      <Card>
        <h2 className="text-base font-semibold mb-4">{t.detail_info_heading}</h2>
        <div className="space-y-1.5 text-sm">
          <div className="flex justify-between">
            <span className="text-muted-foreground">
              {current.telegram_id != null ? t.row_telegram_id : t.row_email}
            </span>
            <span className="font-medium">{formatAdminUserIdentity(current)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">Username</span>
            <span className="font-medium">{current.username ? `@${current.username}` : "—"}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_name_label}</span>
            <span className="font-medium">{displayName}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_registered_label}</span>
            <span className="font-medium">{formatDateTime(current.created_at, lang)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_last_activity_label}</span>
            <span className="font-medium">
              {current.last_activity_at ? formatDateTime(current.last_activity_at, lang) : "—"}
            </span>
          </div>
        </div>
      </Card>

      <Card>
        <h2 className="text-base font-semibold mb-4">{t.detail_privilege_heading}</h2>
        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.detail_privilege_label}</label>
            <select
              value={current.privilege_id}
              onChange={(e) => assignPrivilege(Number(e.target.value))}
              disabled={pending !== null || privileges === null || !canManage}
              className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50"
            >
              {privileges === null && <option value={current.privilege_id}>#{current.privilege_id}</option>}
              {privileges?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.detail_campaign_label}</label>
            <select
              value={current.campaign_id ?? ""}
              onChange={(e) => assignCampaign(e.target.value === "" ? null : Number(e.target.value))}
              disabled={pending !== null || campaigns === null || !canManage}
              className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50"
            >
              <option value="">{t.detail_campaign_none}</option>
              {campaigns?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        </div>
      </Card>

      <div className="grid sm:grid-cols-2 gap-4">
        <Card>
          <h2 className="text-base font-semibold mb-4">{t.detail_balance_heading}</h2>
          <div className="space-y-1.5 text-sm">
            <div className="flex justify-between">
              <span className="text-muted-foreground">{t.detail_balance_current_label}</span>
              <span className="font-semibold text-accent-bright">{formatRub(current.balance)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">{t.detail_balance_spent_label}</span>
              <span className="font-medium">{formatRub(current.total_spent)}</span>
            </div>
          </div>
        </Card>

        <Card>
          <h2 className="text-base font-semibold mb-4">{t.detail_subscription_heading}</h2>
          {currentFreeze ? (
            <FrozenSubscriptionDetails freeze={currentFreeze} planName={current.current_plan_name} lang={lang} t={t} />
          ) : current.subscription_status === "inactive" ? (
            <p className="text-sm text-muted-foreground">{t.detail_subscription_none}</p>
          ) : (
            <div className="space-y-1.5 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">{t.detail_plan_label}</span>
                <span className="font-medium">{current.current_plan_name ?? "—"}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">{t.detail_expires_label}</span>
                <span className="font-medium">
                  {current.subscription_expires_at ? formatDate(current.subscription_expires_at, lang) : "—"}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">{t.detail_traffic_label}</span>
                <span className="font-medium">
                  {formatBytes(current.traffic_used_bytes)} /{" "}
                  {current.traffic_limit_bytes !== null ? formatBytes(current.traffic_limit_bytes) : "∞"}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">{t.detail_devices_label}</span>
                <span className="font-medium">
                  {current.devices_connected} / {current.device_limit}
                </span>
              </div>
            </div>
          )}
        </Card>
      </div>

      <Card>
        {current.is_banned && (current.ban_reason || current.ban_until) && (
          <div className="mb-4 rounded-lg border border-accent-bright/30 bg-accent/10 px-4 py-3 text-sm space-y-0.5">
            {current.ban_reason && (
              <p>
                <span className="text-muted-foreground">{t.detail_ban_reason_shown}:</span> {current.ban_reason}
              </p>
            )}
            {current.ban_until && (
              <p>
                <span className="text-muted-foreground">{t.detail_ban_until_shown}:</span>{" "}
                {formatDateTime(current.ban_until, lang)}
              </p>
            )}
          </div>
        )}
        <div className="flex flex-wrap gap-3">
          <Can permission="admin.database.manage">
            {!isSelf && (
              <button
                type="button"
                onClick={() => (current.is_banned ? unban() : setBanModalOpen(true))}
                disabled={pending !== null}
                className={buttonVariants({
                  variant: "secondary",
                  size: "sm",
                  className: current.is_banned
                    ? "border-green-500/30 text-green-500 hover:border-green-500/30 hover:bg-green-500/10"
                    : "border-accent-bright/30 text-accent-bright hover:border-accent-bright/30 hover:bg-accent/10",
                })}
              >
                {current.is_banned ? t.detail_unban_button : t.detail_ban_button}
              </button>
            )}
          </Can>
          <Can permission="admin.database.delete">
            {!isSelf && (
              <button
                type="button"
                onClick={deleteUser}
                disabled={pending !== null}
                className={buttonVariants({ variant: "secondary", size: "sm", className: "border-accent-bright/30 text-accent-bright hover:border-accent-bright/30 hover:bg-accent/10" })}
              >
                {t.detail_delete_button}
              </button>
            )}
          </Can>
          <Can permission="admin.database.manage">
            <button
              type="button"
              onClick={regenerateLink}
              disabled={pending !== null || current.subscription_url === null}
              className={buttonVariants({ variant: "secondary", size: "sm" })}
            >
              {t.detail_regen_link_button}
            </button>
            <button
              type="button"
              onClick={resetTrial}
              disabled={pending !== null || !current.trial_used}
              className={buttonVariants({ variant: "secondary", size: "sm", className: "disabled:hover:bg-transparent disabled:hover:border-border" })}
            >
              {t.detail_trial_reset_button}
            </button>
          </Can>
        </div>
        {error && <p className="mt-3 text-xs text-accent-bright">{error}</p>}
      </Card>

      <ModalPresence>
        {banModalOpen && (
          <BanUserModal
            t={t}
            submitting={pending === "ban"}
            onClose={() => setBanModalOpen(false)}
            onSubmit={submitBan}
          />
        )}
      </ModalPresence>
    </div>
  );
}
