import { AlertTriangle } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import type { Locale, Translations } from "@/lib/i18n";
import type { PublicMaintenanceStatus } from "@/lib/api";

interface MaintenanceNoticeProps {
  status: PublicMaintenanceStatus;
  lang: Locale;
  t: Translations["service_unavailable"];
}

export function MaintenanceNotice({ status, lang, t }: MaintenanceNoticeProps) {
  return (
    <div role="status" className="border-b border-amber-500/30 bg-amber-500/10">
      <div className="mx-auto flex max-w-7xl flex-col gap-1 px-4 py-3 text-sm sm:px-6">
        <div className="flex items-center gap-2 font-medium text-amber-500">
          <AlertTriangle size={16} className="shrink-0" />
          <span>{t.maintenance_heading}</span>
        </div>
        <p className="pl-6 text-xs text-muted-foreground">
          {status.message || t.maintenance_description}
          {status.ends_at && (
            <span className="block mt-1 text-amber-500/80">
              {t.maintenance_until.replace("{date}", formatDateTime(status.ends_at, lang))}
            </span>
          )}
        </p>
      </div>
    </div>
  );
}
