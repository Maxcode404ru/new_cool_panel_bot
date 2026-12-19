"use client";

import { useState } from "react";
import { formatBytes, formatUptime } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminNode } from "@/lib/api";
import { cardVariants } from "@/components/ui/card";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface NodeListProps {
  nodes: AdminNode[] | null;
  lang: Locale;
  t: Translations["admin_statistics"];
}

function statusBadge(node: AdminNode, t: Translations["admin_statistics"]) {
  if (node.is_disabled) {
    return { label: t.node_status_disabled, className: "text-muted-foreground" };
  }
  if (node.is_connected) {
    return { label: t.node_status_online, className: "text-green-500 border-green-500/30 bg-green-500/10" };
  }
  return { label: t.node_status_offline, className: "text-accent-bright border-accent-bright/30 bg-accent-bright/10" };
}

export function NodeList({ nodes, lang, t }: NodeListProps) {
  const [items, setItems] = useState(nodes ?? []);
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function toggle(node: AdminNode) {
    if (!node.is_disabled && !window.confirm(t.node_disable_confirm)) return;
    setPending(node.uuid);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/nodes/${node.uuid}/toggle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disabled: !node.is_disabled }),
      });
      if (!res.ok) throw new Error("toggle failed");
      const updated: AdminNode = await res.json();
      setItems((prev) => prev.map((n) => (n.uuid === node.uuid ? updated : n)));
    } catch {
      setError(t.node_action_error);
    } finally {
      setPending(null);
    }
  }

  async function restart(node: AdminNode) {
    if (!window.confirm(t.node_restart_confirm)) return;
    setPending(node.uuid);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/nodes/${node.uuid}/restart`, { method: "POST" });
      if (!res.ok) throw new Error("restart failed");
    } catch {
      setError(t.node_action_error);
    } finally {
      setPending(null);
    }
  }

  if (nodes === null) {
    return <p className="text-sm text-muted-foreground">{t.nodes_unavailable}</p>;
  }
  if (items.length === 0) {
    return <p className="text-sm text-muted-foreground">{t.nodes_empty}</p>;
  }

  return (
    <div className="space-y-2">
      {error && <p className="text-sm text-accent-bright">{error}</p>}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {items.map((node) => {
          const status = statusBadge(node, t);
          const busy = pending === node.uuid;
          return (
            <div key={node.uuid} className={cardVariants({ padding: "sm", className: "space-y-3" })}>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 mb-0.5">
                    <span
                      className={`inline-block w-2 h-2 rounded-full shrink-0 ${
                        node.is_disabled ? "bg-muted-foreground" : node.is_connected ? "bg-green-500" : "bg-accent-bright"
                      }`}
                    />
                    <span className="text-sm font-semibold truncate">{node.name}</span>
                  </div>
                  <div className="text-xs text-muted-foreground truncate">{node.address}</div>
                </div>
                <Badge variant="muted" className={status.className}>
                  {status.label}
                </Badge>
              </div>

              {node.xray_version && (
                <div className="text-xs text-muted-foreground">
                  Xray {node.xray_version}
                </div>
              )}

              <div className="grid grid-cols-2 gap-2 text-sm">
                <div className="bg-background/40 border border-border rounded-md px-2.5 py-1.5">
                  <div className="text-[11px] text-muted-foreground">{t.node_online_label}</div>
                  <div className="font-semibold">{node.users_online.toLocaleString("ru-RU")}</div>
                </div>
                <div className="bg-background/40 border border-border rounded-md px-2.5 py-1.5">
                  <div className="text-[11px] text-muted-foreground">{t.node_traffic_label}</div>
                  <div className="font-semibold">
                    {node.traffic_used_bytes !== null ? formatBytes(node.traffic_used_bytes) : "—"}
                  </div>
                </div>
              </div>

              {node.uptime_seconds !== null && (
                <div className="text-xs text-muted-foreground">
                  {t.node_uptime_label}: {formatUptime(node.uptime_seconds, lang)}
                </div>
              )}

              <Can permission="admin.administration.manage">
                <div className="flex items-center gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => toggle(node)}
                    disabled={busy}
                    className={`flex-1 inline-flex items-center justify-center rounded-lg px-3 py-2 text-xs font-medium border transition-colors disabled:opacity-50 ${
                      node.is_disabled
                        ? "border-green-500/30 text-green-500 hover:bg-green-500/10"
                        : "border-amber-500/30 text-amber-500 hover:bg-amber-500/10"
                    }`}
                  >
                    {node.is_disabled ? t.node_enable_button : t.node_disable_button}
                  </button>
                  <button
                    type="button"
                    onClick={() => restart(node)}
                    disabled={busy}
                    aria-label={t.node_restart_button}
                    className="shrink-0 rounded-lg border border-border px-3 py-2 text-xs text-muted-foreground transition-colors hover:text-foreground hover:bg-muted disabled:opacity-50"
                  >
                    {t.node_restart_button}
                  </button>
                </div>
              </Can>
            </div>
          );
        })}
      </div>
    </div>
  );
}
