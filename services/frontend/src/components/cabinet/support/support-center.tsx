"use client";

import { useState } from "react";
import { TicketSidebar } from "@/components/cabinet/support/ticket-sidebar";
import { TicketThread } from "@/components/cabinet/support/ticket-thread";
import { NewTicketForm } from "@/components/cabinet/support/new-ticket-form";
import { buttonVariants } from "@/components/ui/button-variants";
import { useEventSource } from "@/hooks/use-event-source";
import type { Translations, Locale } from "@/lib/i18n";
import type { Ticket } from "@/lib/api";
import { mergeSupportTicketMessage, parseSupportTicketMessageEvent } from "@/lib/support-ticket-events";

interface SupportCenterProps {
  initialTickets: Ticket[];
  initialSelectedId: number | null;
  initialCategory: string | null;
  categories: string[];
  t: Translations["support"];
  lang: Locale;
  multiImageEnabled: boolean;
}

type Mode = { kind: "empty" } | { kind: "create" } | { kind: "ticket"; id: number; initialError?: string };

export function SupportCenter({ initialTickets, initialSelectedId, initialCategory, categories, t, lang, multiImageEnabled }: SupportCenterProps) {
  const [tickets, setTickets] = useState(initialTickets);
  const [mode, setMode] = useState<Mode>(
    initialSelectedId !== null && initialTickets.some((ticket) => ticket.id === initialSelectedId)
      ? { kind: "ticket", id: initialSelectedId }
      : { kind: "create" }
  );

  useEventSource("/api/cabinet/notifications/stream", {
    // Refresh the selected ticket after reconnecting because the stream carries no history.
    connected: () => {
      if (mode.kind === "ticket") {
        fetch(`/api/cabinet/support/tickets/${mode.id}`)
          .then((res) => (res.ok ? res.json() : null))
          .then((fresh: Ticket | null) => {
            if (fresh) handleUpdate(fresh);
          })
          .catch(() => {});
      }
    },
    ticket_message: (data) => {
      const event = parseSupportTicketMessageEvent(data);
      if (!event || event.sender_type !== "admin") return;
      setTickets((prev) => prev.map((ticket) => mergeSupportTicketMessage(ticket, event)));
    },
  });

  function selectTicket(id: number, initialError?: string) {
    setMode({ kind: "ticket", id, initialError });
    window.history.replaceState(window.history.state, "", `/support?ticket=${id}`);
    fetch(`/api/cabinet/notifications/read-all?ticket_id=${id}`, { method: "POST" }).catch(() => {});
  }

  function openCreate() {
    setMode({ kind: "create" });
    window.history.replaceState(window.history.state, "", "/support");
  }

  function handleUpdate(updated: Ticket) {
    setTickets((prev) => prev.map((ticket) => (ticket.id === updated.id ? updated : ticket)));
  }

  function handleCreated(ticket: Ticket, warning?: string) {
    setTickets((prev) => [ticket, ...prev]);
    selectTicket(ticket.id, warning);
  }

  const selectedTicket = mode.kind === "ticket" ? tickets.find((ticket) => ticket.id === mode.id) ?? null : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>
        {mode.kind === "ticket" && (
          <button
            type="button"
            onClick={openCreate}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "shrink-0 whitespace-nowrap" })}
          >
            {t.create_heading}
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[320px_1fr] gap-4 items-start">
        <div className="min-w-0">
          <TicketSidebar
            tickets={tickets}
            selectedId={mode.kind === "ticket" ? mode.id : null}
            onSelect={selectTicket}
            t={t}
            lang={lang}
          />
        </div>

        <div className="min-w-0">
          {mode.kind === "create" && (
            <NewTicketForm
              categories={categories}
              initialCategory={initialCategory}
              t={t}
              multiImageEnabled={multiImageEnabled}
              onCancel={() => setMode({ kind: "empty" })}
              onCreated={handleCreated}
            />
          )}
          {mode.kind === "ticket" &&
            (selectedTicket ? (
              <TicketThread
                key={selectedTicket.id}
                initialTicket={selectedTicket}
                t={t}
                lang={lang}
                multiImageEnabled={multiImageEnabled}
                onUpdate={handleUpdate}
                remoteTicket={selectedTicket}
                initialError={mode.initialError}
              />
            ) : (
              <p className="text-sm text-muted-foreground">{t.thread_unavailable}</p>
            ))}
          {mode.kind === "empty" && (
            <div className="bg-muted/90 border border-border border-dashed rounded-xl h-full min-h-64 flex items-center justify-center p-6">
              <p className="text-sm text-muted-foreground text-center">
                {t.empty_state_prefix}{" "}
                <button type="button" onClick={openCreate} className="text-accent-bright hover:opacity-80 underline">
                  {t.empty_state_link}
                </button>
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
