import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";

interface PaginationProps {
  basePath: string;
  page: number;
  pageSize: number;
  total: number;
  prevLabel: string;
  nextLabel: string;
  pageLabel: string;
  ofLabel: string;
  pageParam?: string;
  extraParams?: Record<string, string>;
}

function buildHref(basePath: string, pageParam: string, page: number, extraParams?: Record<string, string>): string {
  const params = new URLSearchParams(extraParams);
  params.set(pageParam, String(page));
  return `${basePath}?${params.toString()}`;
}

export function Pagination({
  basePath,
  page,
  pageSize,
  total,
  prevLabel,
  nextLabel,
  pageLabel,
  ofLabel,
  pageParam = "page",
  extraParams,
}: PaginationProps) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  if (totalPages <= 1) return null;

  return (
    <div className="flex items-center justify-center gap-3 text-sm">
      {page > 1 ? (
        <Link
          href={buildHref(basePath, pageParam, page - 1, extraParams)}
          className="flex items-center gap-1 text-muted-foreground hover:text-foreground transition-colors"
        >
          <ChevronLeft size={16} />
          {prevLabel}
        </Link>
      ) : (
        <span className="flex items-center gap-1 text-muted-foreground/40">
          <ChevronLeft size={16} />
          {prevLabel}
        </span>
      )}
      <span className="text-muted-foreground">
        {pageLabel} {page} {ofLabel} {totalPages}
      </span>
      {page < totalPages ? (
        <Link
          href={buildHref(basePath, pageParam, page + 1, extraParams)}
          className="flex items-center gap-1 text-muted-foreground hover:text-foreground transition-colors"
        >
          {nextLabel}
          <ChevronRight size={16} />
        </Link>
      ) : (
        <span className="flex items-center gap-1 text-muted-foreground/40">
          {nextLabel}
          <ChevronRight size={16} />
        </span>
      )}
    </div>
  );
}
