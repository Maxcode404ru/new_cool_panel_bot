"use client";

import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import { categoryLabel, sortCategories } from "@/lib/support";
import { hasPendingTicketReply } from "@/lib/support-ticket-status";
import { formatDateTime } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminTicket } from "@/lib/api";
import { cardVariants } from "@/components/ui/card";

interface AdminTicketSidebarProps {
  openTickets: AdminTicket[];
  closedTickets: AdminTicket[];
  closedTotal: number;
  closedExpanded: boolean;
  closedLoading: boolean;
  hasMoreClosed: boolean;
  onToggleClosed: () => void;
  onLoadMoreClosed: () => void;
  openLoading: boolean;
  category: string;
  onCategoryChange: (category: string) => void;
  categories: string[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  t: Translations["admin_support"];
  lang: Locale;
}

function matchesSearch(ticket: AdminTicket, query: string, t: Translations["admin_support"]): boolean {
  if (!query) return true;
  const haystack = [
    String(ticket.id),
    categoryLabel(t, ticket.category),
    ticket.username ?? "",
    ticket.user_telegram_id ? String(ticket.user_telegram_id) : "",
    ...ticket.messages.map((m) => m.text ?? ""),
  ]
    .join(" ")
    .toLowerCase();
  return haystack.includes(query.toLowerCase());
}

function TicketRow({
  ticket,
  active,
  onSelect,
  t,
  lang,
}: {
  ticket: AdminTicket;
  active: boolean;
  onSelect: () => void;
  t: Translations["admin_support"];
  lang: Locale;
}) {
  const lastMessage = ticket.messages[ticket.messages.length - 1];
  return (
    <button
      type="button"
      onClick={onSelect}
      className={`w-full text-left rounded-lg p-3 border transition-colors ${
        active ? "border-accent-mid bg-muted" : "border-transparent hover:bg-muted/60"
      }`}
    >
      <div className="flex items-center justify-between gap-2 mb-0.5">
        <span className="text-sm font-medium truncate flex items-center gap-1.5">
          #{ticket.id} · {categoryLabel(t, ticket.category)}
        </span>
        {hasPendingTicketReply(ticket.status, ticket.messages, "user") && (
          <span className="w-1.5 h-1.5 rounded-full bg-accent-bright shrink-0" />
        )}
      </div>
      <div className="text-xs text-muted-foreground truncate">
        {ticket.username ? `@${ticket.username}` : ticket.user_telegram_id ?? t.row_user_unknown}
      </div>
      {lastMessage?.text && <div className="text-xs text-muted-foreground truncate">{lastMessage.text}</div>}
      <div className="text-[11px] text-muted-foreground mt-0.5">{formatDateTime(ticket.updated_at, lang)}</div>
    </button>
  );
}

export function AdminTicketSidebar({
  openTickets,
  closedTickets,
  closedTotal,
  closedExpanded,
  closedLoading,
  hasMoreClosed,
  onToggleClosed,
  onLoadMoreClosed,
  openLoading,
  category,
  onCategoryChange,
  categories: categoriesProp,
  selectedId,
  onSelect,
  t,
  lang,
}: AdminTicketSidebarProps) {
  const [search, setSearch] = useState("");
  const categories = sortCategories(categoriesProp);

  const filteredOpen = useMemo(() => openTickets.filter((ticket) => matchesSearch(ticket, search, t)), [openTickets, search, t]);
  const filteredClosed = useMemo(() => closedTickets.filter((ticket) => matchesSearch(ticket, search, t)), [closedTickets, search, t]);

  return (
    <div className={cardVariants({ padding: "none", className: "min-w-0 flex flex-col overflow-hidden" })}>
      <div className="p-3 border-b border-border space-y-2">
        <div className="relative">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t.search_placeholder}
            className="w-full bg-background/60 border border-border rounded-lg pl-9 pr-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
          />
        </div>
        <select
          value={category}
          onChange={(e) => onCategoryChange(e.target.value)}
          className="w-full bg-background/60 border border-border rounded-lg px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
        >
          <option value="">{t.filter_category_all}</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {categoryLabel(t, c)}
            </option>
          ))}
        </select>
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {openLoading ? (
          <p className="text-xs text-muted-foreground text-center py-4">…</p>
        ) : filteredOpen.length === 0 ? (
          <p className="text-xs text-muted-foreground text-center py-4">{t.no_open_tickets}</p>
        ) : (
          filteredOpen.map((ticket) => (
            <TicketRow key={ticket.id} ticket={ticket} active={ticket.id === selectedId} onSelect={() => onSelect(ticket.id)} t={t} lang={lang} />
          ))
        )}
      </div>

      <div className="border-t border-border">
        <button
          type="button"
          onClick={onToggleClosed}
          className="w-full flex items-center justify-between px-3 py-2.5 text-sm font-medium hover:bg-muted/60 transition-colors"
        >
          <span className="flex items-center gap-2">
            {t.closed_tickets_heading}
            <Badge variant="muted">{closedTotal}</Badge>
          </span>
        </button>
        <MenuPresence>
          {closedExpanded && (
            <MenuReveal className="p-2 pt-0 space-y-1 max-h-64 overflow-y-auto">
              {filteredClosed.length === 0 && !closedLoading ? (
                <p className="text-xs text-muted-foreground text-center py-3">{t.no_closed_tickets}</p>
              ) : (
                filteredClosed.map((ticket) => (
                  <TicketRow key={ticket.id} ticket={ticket} active={ticket.id === selectedId} onSelect={() => onSelect(ticket.id)} t={t} lang={lang} />
                ))
              )}
              {hasMoreClosed && (
                <button
                  type="button"
                  onClick={onLoadMoreClosed}
                  disabled={closedLoading}
                  className="w-full text-center text-xs text-accent-bright hover:opacity-80 transition-opacity py-2 disabled:opacity-50"
                >
                  {t.load_more_button}
                </button>
              )}
            </MenuReveal>
          )}
        </MenuPresence>
      </div>
    </div>
  );
}
