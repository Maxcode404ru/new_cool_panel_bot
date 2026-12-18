"use client";

import { useState } from "react";
import { AdminTicketSidebar } from "@/components/cabinet/admin/support/admin-ticket-sidebar";
import { AdminTicketThread } from "@/components/cabinet/admin/support/admin-ticket-thread";
import { useEventSource } from "@/hooks/use-event-source";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminTicket, AdminTicketListResponse } from "@/lib/api";
import { parseSupportTicketMessageEvent } from "@/lib/support-ticket-events";

const OPEN_PAGE_SIZE = 50;
const CLOSED_PAGE_SIZE = 20;

interface AdminSupportCenterProps {
  initialOpenTickets: AdminTicket[];
  initialClosedTotal: number;
  initialSelectedId: number | null;
  initialSelectedTicket: AdminTicket | null;
  categories: string[];
  t: Translations["admin_support"];
  lang: Locale;
  multiImageEnabled: boolean;
}

async function fetchTickets(params: Record<string, string>): Promise<AdminTicketListResponse | null> {
  const search = new URLSearchParams(params);
  const res = await fetch(`/api/cabinet/admin/support/tickets?${search.toString()}`);
  if (!res.ok) return null;
  return res.json();
}

async function fetchTicket(id: number): Promise<AdminTicket | null> {
  const res = await fetch(`/api/cabinet/admin/support/tickets/${id}`);
  if (!res.ok) return null;
  return res.json();
}

function moveToFront(ids: number[], id: number): number[] {
  return [id, ...ids.filter((existing) => existing !== id)];
}

export function AdminSupportCenter({
  initialOpenTickets,
  initialClosedTotal,
  initialSelectedId,
  initialSelectedTicket,
  categories,
  t,
  lang,
  multiImageEnabled,
}: AdminSupportCenterProps) {
  const [ticketMap, setTicketMap] = useState<Record<number, AdminTicket>>(() => {
    const map: Record<number, AdminTicket> = {};
    for (const ticket of initialOpenTickets) map[ticket.id] = ticket;
    if (initialSelectedTicket) map[initialSelectedTicket.id] = initialSelectedTicket;
    return map;
  });
  const [openIds, setOpenIds] = useState(initialOpenTickets.map((ticket) => ticket.id));
  const [closedIds, setClosedIds] = useState<number[]>(
    initialSelectedTicket?.status === "closed" ? [initialSelectedTicket.id] : []
  );
  const [closedTotal, setClosedTotal] = useState(initialClosedTotal);
  const [closedPage, setClosedPage] = useState(0);
  const [closedExpanded, setClosedExpanded] = useState(Boolean(initialSelectedTicket?.status === "closed"));
  const [closedLoading, setClosedLoading] = useState(false);
  const [openLoading, setOpenLoading] = useState(false);
  const [category, setCategory] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(
    initialSelectedId !== null && ticketMap[initialSelectedId] ? initialSelectedId : null
  );

  function mergeTickets(items: AdminTicket[]) {
    setTicketMap((prev) => {
      const next = { ...prev };
      for (const ticket of items) next[ticket.id] = ticket;
      return next;
    });
  }

  async function loadOpen(cat: string) {
    setOpenLoading(true);
    try {
      const params: Record<string, string> = { status: "open", page: "1", page_size: String(OPEN_PAGE_SIZE) };
      if (cat) params.category = cat;
      const data = await fetchTickets(params);
      if (data) {
        mergeTickets(data.items);
        setOpenIds(data.items.map((ticket) => ticket.id));
      }
    } finally {
      setOpenLoading(false);
    }
  }

  async function loadClosedPage(page: number, cat: string, append: boolean) {
    setClosedLoading(true);
    try {
      const params: Record<string, string> = { status: "closed", page: String(page), page_size: String(CLOSED_PAGE_SIZE) };
      if (cat) params.category = cat;
      const data = await fetchTickets(params);
      if (data) {
        mergeTickets(data.items);
        setClosedIds((prev) => (append ? [...prev, ...data.items.map((ticket) => ticket.id)] : data.items.map((ticket) => ticket.id)));
        setClosedTotal(data.total);
        setClosedPage(page);
      }
    } finally {
      setClosedLoading(false);
    }
  }

  function handleCategoryChange(cat: string) {
    setCategory(cat);
    setClosedIds([]);
    setClosedPage(0);
    setClosedExpanded(false);
    loadOpen(cat);
  }

  function handleToggleClosed() {
    const next = !closedExpanded;
    setClosedExpanded(next);
    if (next && closedPage === 0) {
      loadClosedPage(1, category, false);
    }
  }

  function handleLoadMoreClosed() {
    loadClosedPage(closedPage + 1, category, true);
  }

  function selectTicket(id: number) {
    setSelectedId(id);
    window.history.replaceState(window.history.state, "", `/admin/support?ticket=${id}`);
  }

  function handleUpdate(updated: AdminTicket) {
    setTicketMap((prev) => ({ ...prev, [updated.id]: updated }));
    if (updated.status === "closed" && openIds.includes(updated.id)) {
      setOpenIds((prev) => prev.filter((id) => id !== updated.id));
      setClosedIds((prev) => (prev.includes(updated.id) ? prev : [updated.id, ...prev]));
      setClosedTotal((prev) => prev + 1);
    }
  }

  useEventSource("/api/cabinet/admin/support/stream", {
    connected: () => {
      loadOpen(category);
      if (selectedId !== null) {
        fetchTicket(selectedId).then((ticket) => {
          if (ticket) setTicketMap((prev) => ({ ...prev, [ticket.id]: ticket }));
        });
      }
    },
    ticket_message: (data) => {
      const event = parseSupportTicketMessageEvent(data, "user");
      if (!event || event.sender_type !== "user") return;
      const existing = ticketMap[event.ticket_id];

      if (!existing) {
        fetchTicket(event.ticket_id).then((ticket) => {
          if (!ticket) return;
          setTicketMap((prev) => ({ ...prev, [ticket.id]: ticket }));
          setOpenIds((prev) => (prev.includes(ticket.id) ? prev : moveToFront(prev, ticket.id)));
        });
        return;
      }

      if (existing.messages.some((m) => m.id === event.message_id)) return;
      const updated: AdminTicket = {
        ...existing,
        updated_at: event.created_at,
        messages: [
          ...existing.messages,
          {
            id: event.message_id,
            sender_type: event.sender_type,
            sender_admin_telegram_id: null,
            text: event.text,
            has_image: event.has_image,
            ...(event.image_ids === undefined ? {} : { image_ids: event.image_ids }),
            created_at: event.created_at,
          },
        ],
      };
      setTicketMap((prev) => ({ ...prev, [event.ticket_id]: updated }));
      if (openIds.includes(event.ticket_id)) setOpenIds((prev) => moveToFront(prev, event.ticket_id));
      else if (closedIds.includes(event.ticket_id)) setClosedIds((prev) => moveToFront(prev, event.ticket_id));
    },
  });

  const openTickets = openIds.map((id) => ticketMap[id]).filter((ticket): ticket is AdminTicket => Boolean(ticket));
  const closedTickets = closedIds.map((id) => ticketMap[id]).filter((ticket): ticket is AdminTicket => Boolean(ticket));
  const selectedTicket = selectedId !== null ? ticketMap[selectedId] ?? null : null;
  const hasMoreClosed = closedIds.length < closedTotal;

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>

      <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-4 items-start">
        <AdminTicketSidebar
          openTickets={openTickets}
          closedTickets={closedTickets}
          closedTotal={closedTotal}
          closedExpanded={closedExpanded}
          closedLoading={closedLoading}
          hasMoreClosed={hasMoreClosed}
          onToggleClosed={handleToggleClosed}
          onLoadMoreClosed={handleLoadMoreClosed}
          openLoading={openLoading}
          category={category}
          onCategoryChange={handleCategoryChange}
          categories={categories}
          selectedId={selectedId}
          onSelect={selectTicket}
          t={t}
          lang={lang}
        />

        <div className="min-w-0">
          {selectedTicket ? (
            <AdminTicketThread
              key={selectedTicket.id}
              initialTicket={selectedTicket}
              remoteTicket={selectedTicket}
              t={t}
              lang={lang}
              multiImageEnabled={multiImageEnabled}
              onUpdate={handleUpdate}
            />
          ) : (
            <div className="bg-muted/90 border border-border border-dashed rounded-xl h-full min-h-64 flex items-center justify-center p-6">
              <p className="text-sm text-muted-foreground">{selectedId !== null ? t.thread_unavailable : t.empty_state_text}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
