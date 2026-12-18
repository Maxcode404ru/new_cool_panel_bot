import { formatDateTime } from "@/lib/format";
import { Pagination } from "@/components/cabinet/pagination";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminUserSubscriptionRequestsResponse } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface RequestsHistoryCardProps {
  userId: number;
  data: AdminUserSubscriptionRequestsResponse | null;
  lang: Locale;
  t: Translations["admin_users"];
}

export function RequestsHistoryCard({ userId, data, lang, t }: RequestsHistoryCardProps) {
  return (
    <Card>
      <h2 className="text-base font-semibold mb-4">{t.detail_requests_heading}</h2>

      {data === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.detail_unavailable}</p>
      ) : data.items.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.detail_requests_empty}</p>
      ) : (
        <>
          <div className="overflow-x-auto mb-4">
            <table className="w-full text-sm min-w-[480px]">
              <thead>
                <tr className="text-left text-xs text-muted-foreground border-b border-border">
                  <th className="pb-2 pr-2 font-medium">{t.detail_requests_col_date}</th>
                  <th className="pb-2 px-2 font-medium">{t.detail_requests_col_ip}</th>
                  <th className="pb-2 pl-2 font-medium">{t.detail_requests_col_useragent}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((item, idx) => (
                  <tr key={idx} className="border-b border-border/50 last:border-0">
                    <td className="py-2 pr-2 whitespace-nowrap">{formatDateTime(item.requested_at, lang)}</td>
                    <td className="py-2 px-2 whitespace-nowrap font-mono text-xs">{item.ip ?? "—"}</td>
                    <td className="py-2 pl-2 text-xs text-muted-foreground truncate max-w-[240px]">
                      {item.user_agent ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            basePath={`/admin/database/users/${userId}`}
            page={data.page}
            pageSize={data.page_size}
            total={data.total}
            prevLabel={t.pagination_prev}
            nextLabel={t.pagination_next}
            pageLabel={t.pagination_page_label}
            ofLabel={t.pagination_of_label}
            pageParam="req_page"
            extraParams={{ tab: "subscription" }}
          />
        </>
      )}
    </Card>
  );
}
