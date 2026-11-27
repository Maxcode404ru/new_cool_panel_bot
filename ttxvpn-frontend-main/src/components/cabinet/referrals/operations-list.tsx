import { formatDate, formatRub } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Pagination } from "@/components/cabinet/pagination";
import type { Translations, Locale } from "@/lib/i18n";
import type { ReferralOperationItem } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface OperationsListProps {
  items: ReferralOperationItem[] | null;
  total: number;
  page: number;
  pageSize: number;
  invitedPage: number;
  t: Translations["referrals"];
  lang: Locale;
}

export function OperationsList({ items, total, page, pageSize, invitedPage, t, lang }: OperationsListProps) {
  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.operations_heading}</h2>

      {items === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.operations_unavailable}</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.operations_empty}</p>
      ) : (
        <>
          <div className="space-y-2 mb-4">
            {items.map((item, idx) => (
              <div
                key={idx}
                className="flex items-center justify-between gap-3 bg-background/40 border border-border rounded-lg px-3 py-2.5 text-sm"
              >
                <div className="min-w-0">
                  <div className="font-medium truncate flex items-center gap-1.5">
                    {item.referred_user_name}
                    {item.is_bonus && (
                      <Badge variant="accent" className="shrink-0">
                        {t.bonus_badge}
                      </Badge>
                    )}
                  </div>
                  <div className="text-xs text-muted-foreground">{formatDate(item.created_at, lang)}</div>
                </div>
                <span className="font-semibold text-green-500 whitespace-nowrap">+{formatRub(item.amount)}</span>
              </div>
            ))}
          </div>
          <Pagination
            basePath="/referrals"
            page={page}
            pageSize={pageSize}
            total={total}
            pageParam="ops_page"
            extraParams={{ invited_page: String(invitedPage) }}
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
