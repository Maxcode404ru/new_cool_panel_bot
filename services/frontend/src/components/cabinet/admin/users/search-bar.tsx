"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Search } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import { buttonVariants } from "@/components/ui/button-variants";

interface SearchBarProps {
  query: string;
  pageSize: number;
  t: Translations["admin_users"];
}

export function SearchBar({ query, pageSize, t }: SearchBarProps) {
  const router = useRouter();
  const [value, setValue] = useState(query);

  useEffect(() => {
    setValue(query);
  }, [query]);

  useEffect(() => {
    const normalized = value.trim();
    if (normalized === query) return;
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams();
      if (normalized) params.set("q", normalized);
      params.set("page", "1");
      params.set("page_size", String(pageSize));
      router.replace(`/admin/database/users?${params.toString()}`, { scroll: false });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [pageSize, query, router, value]);

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalized = value.trim();
    const params = new URLSearchParams();
    if (normalized) params.set("q", normalized);
    params.set("page", "1");
    params.set("page_size", String(pageSize));
    router.replace(`/admin/database/users?${params.toString()}`, { scroll: false });
  }

  return (
    <form onSubmit={submit} className="flex gap-2">
      <input type="hidden" name="page_size" value={pageSize} />
      <div className="relative flex-1">
        <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
        <input
          type="text"
          name="q"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={t.search_placeholder}
          className="w-full bg-muted/90 border border-border rounded-lg pl-9 pr-3 py-2.5 text-sm focus:outline-hidden focus:border-accent-mid"
        />
      </div>
      <button
        type="submit"
        className={buttonVariants({ variant: "primary", className: "shrink-0" })}
      >
        {t.search_button}
      </button>
    </form>
  );
}
