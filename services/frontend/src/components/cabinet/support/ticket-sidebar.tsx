"use client";

import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import { categoryLabel } from "@/lib/support";
import { hasPendingTicketReply } from "@/lib/support-ticket-status";
import { formatDateTime } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { Ticket } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface TicketSidebarProps {
  tickets: Ticket[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  t: Translations["support"];
  lang: Locale;
}

function matchesSearch(ticket: Ticket, query: string, t: Translations["support"]): boolean {
  if (!query) return true;
  const haystack = [
    String(ticket.id),
    categoryLabel(t, ticket.category),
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
  ticket: Ticket;
  active: boolean;
  onSelect: () => void;
  t: Translations["support"];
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
        {hasPendingTicketReply(ticket.status, ticket.messages, "admin") && (
          <span className="w-1.5 h-1.5 rounded-full bg-accent-bright shrink-0" />
        )}
      </div>
      {lastMessage?.text && <div className="text-xs text-muted-foreground truncate">{lastMessage.text}</div>}
      <div className="text-[11px] text-muted-foreground mt-0.5">{formatDateTime(ticket.updated_at, lang)}</div>
    </button>
  );
}

export function TicketSidebar({ tickets, selectedId, onSelect, t, lang }: TicketSidebarProps) {
  const [search, setSearch] = useState("");
  const [closedOpen, setClosedOpen] = useState(false);

  const filtered = useMemo(() => tickets.filter((ticket) => matchesSearch(ticket, search, t)), [tickets, search, t]);
  const open = filtered.filter((ticket) => ticket.status === "open");
  const closed = filtered.filter((ticket) => ticket.status === "closed");

  return (
    <Card padding="none" className="flex flex-col overflow-hidden">
      <div className="p-3 border-b border-border">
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
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {open.length === 0 ? (
          <p className="text-xs text-muted-foreground text-center py-4">{t.no_open_tickets}</p>
        ) : (
          open.map((ticket) => (
            <TicketRow
              key={ticket.id}
              ticket={ticket}
              active={ticket.id === selectedId}
              onSelect={() => onSelect(ticket.id)}
              t={t}
              lang={lang}
            />
          ))
        )}
      </div>

      <div className="border-t border-border">
        <button
          type="button"
          onClick={() => setClosedOpen((v) => !v)}
          className="w-full flex items-center justify-between px-3 py-2.5 text-sm font-medium hover:bg-muted/60 transition-colors"
        >
          <span className="flex items-center gap-2">
            {t.closed_tickets_heading}
            <Badge variant="muted">{closed.length}</Badge>
          </span>
        </button>
        <MenuPresence>
          {closedOpen && (
            <MenuReveal className="p-2 pt-0 space-y-1 max-h-64 overflow-y-auto">
              {closed.length === 0 ? (
                <p className="text-xs text-muted-foreground text-center py-3">{t.no_closed_tickets}</p>
              ) : (
                closed.map((ticket) => (
                  <TicketRow
                    key={ticket.id}
                    ticket={ticket}
                    active={ticket.id === selectedId}
                    onSelect={() => onSelect(ticket.id)}
                    t={t}
                    lang={lang}
                  />
                ))
              )}
            </MenuReveal>
          )}
        </MenuPresence>
      </div>
    </Card>
  );
}
