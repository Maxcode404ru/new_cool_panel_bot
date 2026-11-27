import { formatDateTime } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminUserConnectionInfo } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface ConnectionInfoCardProps {
  info: AdminUserConnectionInfo | null;
  lang: Locale;
  t: Translations["admin_users"];
}

export function ConnectionInfoCard({ info, lang, t }: ConnectionInfoCardProps) {
  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.detail_connection_heading}</h2>
      {info === null ? (
        <p className="text-sm text-muted-foreground">{t.detail_unavailable}</p>
      ) : (
        <div className="space-y-1.5 text-sm">
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_first_connected_label}</span>
            <span className="font-medium">{info.first_connected_at ? formatDateTime(info.first_connected_at, lang) : "—"}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_last_connected_label}</span>
            <span className="font-medium">{info.last_connected_at ? formatDateTime(info.last_connected_at, lang) : "—"}</span>
          </div>
        </div>
      )}
    </Card>
  );
}
