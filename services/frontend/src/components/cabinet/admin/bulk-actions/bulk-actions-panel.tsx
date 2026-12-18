"use client";

import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import type { Translations } from "@/lib/i18n";
import type {
  AdminPlan,
  AdminPrivilege,
  AdminCampaign,
  BulkActionFilter,
  BulkActionStatus,
  BulkActionType,
  BulkActionJob,
} from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface BulkActionsPanelProps {
  plans: AdminPlan[] | null;
  privileges: AdminPrivilege[] | null;
  campaigns: AdminCampaign[] | null;
  t: Translations["admin_bulk_actions"];
}

const STATUSES: BulkActionStatus[] = ["active", "expired", "no_subscription", "trial"];
const ACTION_TYPES: BulkActionType[] = ["add_days", "remove_days", "change_plan", "remove_plan", "grant_discount", "set_privilege", "ban"];

function emptyFilter(): BulkActionFilter {
  return { plan_ids: [], privilege_ids: [], campaign_ids: [], statuses: [] };
}

function pillClass(active: boolean): string {
  return cn(
    "px-3 py-1.5 rounded-lg text-xs border transition-colors",
    active ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
  );
}

function textInputClass() {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
}

function Pills<T extends string | number>({ items, selected, onToggle, labelOf, keyOf }: {
  items: T[];
  selected: T[];
  onToggle: (item: T) => void;
  labelOf: (item: T) => string;
  keyOf: (item: T) => string | number;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {items.map((item) => (
        <button key={keyOf(item)} type="button" onClick={() => onToggle(item)} className={pillClass(selected.includes(item))}>
          {labelOf(item)}
        </button>
      ))}
    </div>
  );
}

export function BulkActionsPanel({ plans, privileges, campaigns, t }: BulkActionsPanelProps) {
  const [filter, setFilter] = useState<BulkActionFilter>(emptyFilter());
  const [matchedCount, setMatchedCount] = useState<number | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [actionType, setActionType] = useState<BulkActionType>("add_days");
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [job, setJob] = useState<BulkActionJob | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  function toggleInFilter<K extends "plan_ids" | "privilege_ids" | "campaign_ids">(key: K, id: number) {
    setMatchedCount(null);
    setFilter((prev) => ({
      ...prev,
      [key]: prev[key].includes(id) ? prev[key].filter((x) => x !== id) : [...prev[key], id],
    }));
  }

  function toggleStatus(status: BulkActionStatus) {
    setMatchedCount(null);
    setFilter((prev) => ({
      ...prev,
      statuses: prev.statuses.includes(status) ? prev.statuses.filter((s) => s !== status) : [...prev.statuses, status],
    }));
  }

  function setParam(key: string, value: unknown) {
    setParams((prev) => ({ ...prev, [key]: value }));
  }

  function changeActionType(next: BulkActionType) {
    setActionType(next);
    setParams({});
  }

  async function preview() {
    setPreviewing(true);
    setPreviewError(null);
    try {
      const res = await fetch("/api/cabinet/admin/bulk-actions/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filter),
      });
      if (!res.ok) throw new Error("preview failed");
      const result: { matched_count: number } = await res.json();
      setMatchedCount(result.matched_count);
    } catch {
      setPreviewError(t.action_error);
    } finally {
      setPreviewing(false);
    }
  }

  useEffect(() => {
    if (!job || (job.status !== "pending" && job.status !== "running")) {
      if (pollRef.current) {
        clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }
    pollRef.current = setInterval(async () => {
      try {
        const res = await fetch(`/api/cabinet/admin/bulk-actions/${job.id}`);
        if (!res.ok) return;
        setJob(await res.json());
      } catch {
        // keep polling on transient errors
      }
    }, 2000);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.id, job?.status]);

  async function apply() {
    if (matchedCount !== null && !window.confirm(t.apply_confirm.replace("{count}", String(matchedCount)))) return;
    setApplying(true);
    setApplyError(null);
    try {
      const res = await fetch("/api/cabinet/admin/bulk-actions/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filter, action: { type: actionType, params } }),
      });
      if (!res.ok) throw new Error("apply failed");
      setJob(await res.json());
    } catch {
      setApplyError(t.action_error);
    } finally {
      setApplying(false);
    }
  }

  const jobStatusLabel = job
    ? {
        pending: t.job_status_pending,
        running: t.job_status_running,
        completed: t.job_status_completed,
        completed_with_errors: t.job_status_completed_with_errors,
        failed: t.job_status_failed,
      }[job.status]
    : null;

  return (
    <div className="space-y-6">
      <Card className="space-y-5">
        <h2 className="text-base font-semibold">{t.filter_heading}</h2>

        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.filter_plans}</label>
          {plans === null ? (
            <p className="text-sm text-muted-foreground">{t.plans_unavailable}</p>
          ) : (
            <Pills
              items={plans.map((p) => p.id)}
              selected={filter.plan_ids}
              onToggle={(id) => toggleInFilter("plan_ids", id)}
              labelOf={(id) => plans.find((p) => p.id === id)?.name_ru ?? `#${id}`}
              keyOf={(id) => id}
            />
          )}
        </div>

        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.filter_privileges}</label>
          {privileges === null ? (
            <p className="text-sm text-muted-foreground">{t.privileges_unavailable}</p>
          ) : (
            <Pills
              items={privileges.map((p) => p.id)}
              selected={filter.privilege_ids}
              onToggle={(id) => toggleInFilter("privilege_ids", id)}
              labelOf={(id) => privileges.find((p) => p.id === id)?.name ?? `#${id}`}
              keyOf={(id) => id}
            />
          )}
        </div>

        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.filter_campaigns}</label>
          {campaigns === null ? (
            <p className="text-sm text-muted-foreground">{t.campaigns_unavailable}</p>
          ) : (
            <Pills
              items={campaigns.map((c) => c.id)}
              selected={filter.campaign_ids}
              onToggle={(id) => toggleInFilter("campaign_ids", id)}
              labelOf={(id) => campaigns.find((c) => c.id === id)?.name ?? `#${id}`}
              keyOf={(id) => id}
            />
          )}
        </div>

        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.filter_statuses}</label>
          <Pills
            items={STATUSES}
            selected={filter.statuses}
            onToggle={toggleStatus}
            labelOf={(s) => t[`status_${s}`]}
            keyOf={(s) => s}
          />
        </div>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={preview}
            disabled={previewing}
            className={buttonVariants({ variant: "secondary", size: "sm" })}
          >
            {previewing ? t.previewing : t.preview_button}
          </button>
          {matchedCount !== null && <span className="text-sm text-muted-foreground">{t.preview_result.replace("{count}", String(matchedCount))}</span>}
        </div>
        {previewError && <p className="text-sm text-accent-bright">{previewError}</p>}
      </Card>

      <Card className="space-y-5">
        <h2 className="text-base font-semibold">{t.action_heading}</h2>

        <select
          value={actionType}
          onChange={(e) => changeActionType(e.target.value as BulkActionType)}
          className={textInputClass()}
        >
          {ACTION_TYPES.map((type) => (
            <option key={type} value={type}>
              {t[`action_${type}`]}
            </option>
          ))}
        </select>

        {(actionType === "add_days" || actionType === "remove_days") && (
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_days}</label>
            <input
              type="number"
              min={1}
              value={(params.days as number) ?? ""}
              onChange={(e) => setParam("days", Number(e.target.value))}
              className={`w-32 ${textInputClass()}`}
            />
          </div>
        )}

        {actionType === "change_plan" && (
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_plan}</label>
            <select
              value={(params.plan_id as number) ?? ""}
              onChange={(e) => setParam("plan_id", e.target.value ? Number(e.target.value) : undefined)}
              className={textInputClass()}
            >
              <option value="" disabled>
                {t.field_plan}
              </option>
              {plans?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name_ru}
                </option>
              ))}
            </select>
          </div>
        )}

        {actionType === "grant_discount" && (
          <>
            <div>
              <label className="text-sm text-muted-foreground block mb-1.5">{t.field_percent}</label>
              <input
                type="number"
                min={1}
                max={100}
                value={(params.percent as number) ?? ""}
                onChange={(e) => setParam("percent", Number(e.target.value))}
                className={`w-32 ${textInputClass()}`}
              />
            </div>
            <div>
              <label className="text-sm text-muted-foreground block mb-1.5">{t.field_plan}</label>
              <select
                value={(params.plan_id as number) ?? ""}
                onChange={(e) => setParam("plan_id", e.target.value ? Number(e.target.value) : undefined)}
                className={textInputClass()}
              >
                <option value="">{t.field_plan_any}</option>
                {plans?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name_ru}
                  </option>
                ))}
              </select>
            </div>
          </>
        )}

        {actionType === "set_privilege" && (
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_privilege}</label>
            <select
              value={(params.privilege_id as number) ?? ""}
              onChange={(e) => setParam("privilege_id", e.target.value ? Number(e.target.value) : undefined)}
              className={textInputClass()}
            >
              <option value="" disabled>
                {t.field_privilege}
              </option>
              {privileges?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
        )}

        {actionType === "ban" && (
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_reason}</label>
            <input
              type="text"
              value={(params.reason as string) ?? ""}
              onChange={(e) => setParam("reason", e.target.value)}
              className={textInputClass()}
            />
          </div>
        )}

        <Can permission="admin.database.bulk.manage">
          <button
            type="button"
            onClick={apply}
            disabled={applying || matchedCount === 0}
            className={buttonVariants({ variant: "primary" })}
          >
            {applying ? t.applying : t.apply_button}
          </button>
        </Can>
        {applyError && <p className="text-sm text-accent-bright">{applyError}</p>}
      </Card>

      {job && (
        <Card className="space-y-3">
          <h2 className="text-base font-semibold">{jobStatusLabel}</h2>
          <p className="text-sm text-muted-foreground">
            {t.job_progress_label.replace("{succeeded}", String(job.succeeded_count)).replace("{matched}", String(job.matched_count)).replace("{failed}", String(job.failed_count))}
          </p>
          {job.errors.length > 0 && (
            <div>
              <h3 className="text-sm font-semibold mb-2">{t.job_errors_heading}</h3>
              <div className="space-y-1 max-h-64 overflow-y-auto">
                {job.errors.map((e, idx) => (
                  <p key={idx} className="text-xs text-muted-foreground">
                    #{e.user_id}: {e.error}
                  </p>
                ))}
              </div>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
