import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";
import type { Translations } from "@/lib/i18n";

interface PaginationBarProps {
  query: string;
  page: number;
  pageSize: number;
  total: number;
  t: Translations["admin_users"];
}

const PAGE_SIZES = [30, 50, 100] as const;

function buildHref(query: string, page: number, pageSize: number): string {
  const params = new URLSearchParams();
  if (query) params.set("q", query);
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  return `/admin/database/users?${params.toString()}`;
}

export function PaginationBar({ query, page, pageSize, total, t }: PaginationBarProps) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        {t.page_size_label}
        {PAGE_SIZES.map((size) => (
          <Link
            key={size}
            href={buildHref(query, 1, size)}
            className={`px-2 py-1 rounded-md border transition-colors ${
              size === pageSize ? "border-accent-mid text-foreground bg-muted" : "border-border hover:bg-muted"
            }`}
          >
            {size}
          </Link>
        ))}
      </div>

      <div className="flex items-center gap-3 text-sm">
        {page > 1 ? (
          <Link
            href={buildHref(query, page - 1, pageSize)}
            className="flex items-center gap-1 text-muted-foreground hover:text-foreground transition-colors"
          >
            <ChevronLeft size={16} />
            {t.pagination_prev}
          </Link>
        ) : (
          <span className="flex items-center gap-1 text-muted-foreground/40">
            <ChevronLeft size={16} />
            {t.pagination_prev}
          </span>
        )}
        <span className="text-muted-foreground">
          {t.pagination_page_label} {page} {t.pagination_of_label} {totalPages}
        </span>
        {page < totalPages ? (
          <Link
            href={buildHref(query, page + 1, pageSize)}
            className="flex items-center gap-1 text-muted-foreground hover:text-foreground transition-colors"
          >
            {t.pagination_next}
            <ChevronRight size={16} />
          </Link>
        ) : (
          <span className="flex items-center gap-1 text-muted-foreground/40">
            {t.pagination_next}
            <ChevronRight size={16} />
          </span>
        )}
      </div>
    </div>
  );
}
