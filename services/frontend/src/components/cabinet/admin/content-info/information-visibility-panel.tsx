"use client";

import { useState } from "react";
import { Check, Eye } from "lucide-react";
import { cloneInformationVisibility } from "@/lib/admin-settings-defaults";
import type { AdminInformationVisibility } from "@/lib/api";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { useAdminPermission } from "@/components/cabinet/admin/admin-permissions-provider";

interface InformationVisibilityPanelProps {
  initialVisibility: AdminInformationVisibility | null;
  t: Translations["admin_content_info"];
}

const SECTION_KEYS = ["news", "faq", "documents"] as const;

export function InformationVisibilityPanel({ initialVisibility, t }: InformationVisibilityPanelProps) {
  const canManage = useAdminPermission("admin.content.manage");
  const [visibility, setVisibility] = useState(() => cloneInformationVisibility(initialVisibility));
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setPending(true);
    setSaved(false);
    setError(null);
    try {
      const response = await fetch("/api/cabinet/admin/information/visibility", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ news: visibility.news, faq: visibility.faq, documents: visibility.documents }),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error("save_failed");
      setVisibility(cloneInformationVisibility(body as AdminInformationVisibility));
      setSaved(true);
    } catch {
      setError(t.visibility_save_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <Card>
      <div className="flex items-start gap-3 mb-5">
        <Eye size={20} className="mt-0.5 text-accent-bright shrink-0" />
        <div>
          <h2 className="text-base font-semibold">{t.visibility_heading}</h2>
          <p className="text-sm text-muted-foreground mt-1 max-w-2xl">{t.visibility_description}</p>
        </div>
      </div>
      <div className="divide-y divide-border">
        {SECTION_KEYS.map((key) => (
          <div key={key} className="flex items-center justify-between gap-4 py-3 first:pt-0 last:pb-0">
            <span className="text-sm">{t[`visibility_${key}` as keyof typeof t] as string}</span>
            <Switch
              checked={visibility[key]}
              onCheckedChange={(checked) => {
                setVisibility((current) => ({ ...current, [key]: checked }));
                setSaved(false);
                setError(null);
              }}
              disabled={pending || !canManage}
              ariaLabel={t[`visibility_${key}` as keyof typeof t] as string}
            />
          </div>
        ))}
      </div>
      <div className="mt-5 flex items-center gap-3">
        <Button type="button" onClick={() => void save()} disabled={pending || !canManage}>
          {pending ? t.saving : t.save_button}
        </Button>
        {saved && <span className="inline-flex items-center gap-1 text-xs text-green-500"><Check size={14} />{t.saved_notice}</span>}
        {error && <p className="text-sm text-accent-bright">{error}</p>}
      </div>
    </Card>
  );
}
