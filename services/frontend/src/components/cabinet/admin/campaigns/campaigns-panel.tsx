"use client";

import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ModalPresence } from "@/components/ui/modal-motion";
import { CampaignFormModal } from "@/components/cabinet/admin/campaigns/campaign-form-modal";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import type { AdminCampaign, AdminCampaignCapabilities, AdminCampaignCreateInput, AdminCampaignUpdateInput, AdminPlan, AdminPrivilege } from "@/lib/api";
import type { Locale, Translations } from "@/lib/i18n";
import { formatDate } from "@/lib/format";
import { campaignErrorKey } from "@/lib/campaign-errors";

interface CampaignsPanelProps {
  campaigns: AdminCampaign[] | null;
  capabilities: AdminCampaignCapabilities | null;
  plans: AdminPlan[] | null;
  privileges: AdminPrivilege[] | null;
  lang: Locale;
  t: Translations["admin_campaigns"];
}

type CampaignModalState = { mode: "create" } | { mode: "edit"; campaign: AdminCampaign };

export function CampaignsPanel({ campaigns, capabilities, plans, privileges, lang, t }: CampaignsPanelProps) {
  const [items, setItems] = useState(campaigns ?? []);
  const [modal, setModal] = useState<CampaignModalState | null>(null);
  const [pending, setPending] = useState<number | "create" | "edit" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const featureEnabled = (capabilities?.feature_version ?? 0) >= 1;

  function apiErrorMessage(value: unknown, fallback: string): string {
    const body = value && typeof value === "object" ? value as { error?: unknown; detail?: unknown } : {};
    const code = typeof body.detail === "string" ? body.detail : typeof body.error === "string" ? body.error : "";
    const key = campaignErrorKey(code);
    return key ? t[key] : fallback;
  }

  async function saveCampaign(input: AdminCampaignCreateInput | AdminCampaignUpdateInput): Promise<string | null> {
    if (!modal) return t.action_error;
    const editing = modal.mode === "edit";
    const id = editing ? modal.campaign.id : null;
    setPending(editing ? "edit" : "create");
    setError(null);
    try {
      const response = await fetch(editing ? `/api/cabinet/admin/campaigns/${id}` : "/api/cabinet/admin/campaigns", {
        method: editing ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      });
      const body: unknown = await response.json().catch(() => null);
      if (!response.ok) return apiErrorMessage(body, editing ? t.update_error : t.create_error);
      const updated = body as AdminCampaign;
      setItems((current) => editing
        ? current.map((campaign) => campaign.id === updated.id ? updated : campaign)
        : [...current, updated]);
      setModal(null);
      return null;
    } catch {
      return t.unavailable_error;
    } finally {
      setPending(null);
    }
  }

  async function removeCampaign(campaign: AdminCampaign) {
    setPending(campaign.id);
    setError(null);
    try {
      const response = await fetch(`/api/cabinet/admin/campaigns/${campaign.id}`, { method: "DELETE" });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        setError(apiErrorMessage(body, t.action_error));
        return;
      }
      setItems((current) => current.filter((item) => item.id !== campaign.id));
    } catch {
      setError(t.unavailable_error);
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold">{t.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.description}</p>
          </div>
          <Can permission="admin.marketing.campaigns.manage">
            <Button type="button" onClick={() => { setError(null); setModal({ mode: "create" }); }} disabled={!featureEnabled || pending !== null}>
              {t.create_button}
            </Button>
          </Can>
        </div>
        {!featureEnabled && (
          <p className="mt-4 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs text-muted-foreground" role="status">
            {t.backend_update_required}
          </p>
        )}
        {error && <p className="mt-3 text-sm text-accent-bright" role="alert">{error}</p>}
      </Card>

      {campaigns === null ? (
        <Card><p className="text-sm text-muted-foreground">{t.list_unavailable}</p></Card>
      ) : items.length === 0 ? (
        <Card><p className="text-sm text-muted-foreground">{t.empty_list}</p></Card>
      ) : (
        <div className="space-y-3">
          {items.map((campaign) => (
            <Card key={campaign.id} padding="md" className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="min-w-0 truncate text-sm font-semibold">{campaign.name}</h3>
                  {campaign.label && <code className="rounded border border-border bg-background/50 px-1.5 py-0.5 text-[11px] text-muted-foreground">{campaign.label}</code>}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  <span>{t.users_count_label.replace("{count}", campaign.user_count.toLocaleString(lang))}</span>
                  <span>{t.created_label.replace("{date}", formatDate(campaign.created_at, lang))}</span>
                </div>
                {campaign.bonuses && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {campaign.bonuses.map((bonus, index) => (
                      <span key={bonus.type + index} className="rounded-lg border border-border bg-background/40 px-2 py-0.5 text-[11px] text-muted-foreground">
                        {t[`bonus_${bonus.type}` as keyof typeof t] as string}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                {featureEnabled ? (
                  <Link href={`/admin/marketing/ad-campaigns/${campaign.id}`} className={buttonVariants({ variant: "secondary", size: "xs" })}>
                    {t.statistics_button}
                  </Link>
                ) : (
                  <button type="button" disabled className={buttonVariants({ variant: "secondary", size: "xs" })}>{t.statistics_button}</button>
                )}
                <Can permission="admin.marketing.campaigns.manage">
                  <button
                    type="button"
                    onClick={() => { setError(null); setModal({ mode: "edit", campaign }); }}
                    disabled={!featureEnabled || pending !== null}
                    className={buttonVariants({ variant: "secondary", size: "xs" })}
                  >
                    {t.edit_button}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (window.confirm(`${t.delete_heading}\n\n${t.delete_description.replace("{name}", campaign.name)}`)) {
                        setError(null);
                        void removeCampaign(campaign);
                      }
                    }}
                    disabled={pending !== null}
                    className={buttonVariants({ variant: "secondary", size: "xs", className: "text-accent-bright hover:bg-accent/10" })}
                  >
                    {t.delete_button}
                  </button>
                </Can>
              </div>
            </Card>
          ))}
        </div>
      )}

      <ModalPresence>
        {modal && (
          <CampaignFormModal
            key={modal.mode === "edit" ? `edit-${modal.campaign.id}` : "create"}
            mode={modal.mode}
            campaign={modal.mode === "edit" ? modal.campaign : undefined}
            lang={lang}
            plans={plans}
            privileges={privileges}
            t={t}
            onClose={() => setModal(null)}
            onSave={saveCampaign}
          />
        )}
      </ModalPresence>
    </div>
  );
}
