import { formatDate } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Pagination } from "@/components/cabinet/pagination";
import type { Translations, Locale } from "@/lib/i18n";
import type { ReferralInvitedItem } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface InvitedListProps {
  items: ReferralInvitedItem[] | null;
  total: number;
  page: number;
  pageSize: number;
  opsPage: number;
  t: Translations["referrals"];
  lang: Locale;
}

export function InvitedList({ items, total, page, pageSize, opsPage, t, lang }: InvitedListProps) {
  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.invited_heading}</h2>

      {items === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.invited_unavailable}</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.invited_empty}</p>
      ) : (
        <>
          <div className="space-y-2 mb-4">
            {items.map((item, idx) => (
              <div
                key={idx}
                className="flex items-center justify-between gap-3 bg-background/40 border border-border rounded-lg px-3 py-2.5 text-sm"
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">{item.name}</div>
                  <div className="text-xs text-muted-foreground">{formatDate(item.registered_at, lang)}</div>
                </div>
                <Badge
                  variant="muted"
                  className={item.status === "active" ? "text-green-500 border-green-500/30 bg-green-500/10" : ""}
                >
                  {item.status === "active" ? t.status_active : t.status_registered}
                </Badge>
              </div>
            ))}
          </div>
          <Pagination
            basePath="/referrals"
            page={page}
            pageSize={pageSize}
            total={total}
            pageParam="invited_page"
            extraParams={{ ops_page: String(opsPage) }}
            prevLabel={t.pagination_prev}
            nextLabel={t.pagination_next}
            pageLabel={t.pagination_page_label}
            ofLabel={t.pagination_of_label}
          />
        </>
      )}
    </Card>
  );
}
