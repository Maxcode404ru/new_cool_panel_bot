import type { Ticket } from "./api/support.ts";

export interface SupportTicketMessageEvent<TSender extends "user" | "admin" = "admin"> {
  ticket_id: number;
  message_id: number;
  sender_type: TSender;
  text: string | null;
  has_image: boolean;
  image_ids?: number[];
  created_at: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isPositiveInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value > 0;
}

export function parseSupportTicketMessageEvent(value: unknown): SupportTicketMessageEvent<"admin"> | null;
export function parseSupportTicketMessageEvent(value: unknown, expectedSender: "admin"): SupportTicketMessageEvent<"admin"> | null;
export function parseSupportTicketMessageEvent(value: unknown, expectedSender: "user"): SupportTicketMessageEvent<"user"> | null;
export function parseSupportTicketMessageEvent(
  value: unknown,
  expectedSender: "user" | "admin" = "admin",
): SupportTicketMessageEvent<"user" | "admin"> | null {
  if (!isRecord(value)) return null;

  const {
    ticket_id: ticketId,
    message_id: messageId,
    sender_type: senderType,
    text,
    has_image: hasImage,
    image_ids: imageIds,
    created_at: createdAt,
  } = value;
  if (
    !isPositiveInteger(ticketId) ||
    !isPositiveInteger(messageId) ||
    senderType !== expectedSender ||
    (typeof text !== "string" && text !== null) ||
    typeof hasImage !== "boolean" ||
    (imageIds !== undefined && (!Array.isArray(imageIds) || !imageIds.every(isPositiveInteger))) ||
    typeof createdAt !== "string" ||
    createdAt.trim().length === 0
  ) {
    return null;
  }

  return {
    ticket_id: ticketId,
    message_id: messageId,
    sender_type: expectedSender,
    text,
    has_image: hasImage,
    ...(imageIds === undefined ? {} : { image_ids: imageIds as number[] }),
    created_at: createdAt,
  };
}

export function mergeSupportTicketMessage(ticket: Ticket, event: SupportTicketMessageEvent<"admin">): Ticket {
  if (ticket.id !== event.ticket_id || ticket.messages.some((message) => message.id === event.message_id)) return ticket;

  return {
    ...ticket,
    updated_at: event.created_at,
    messages: [
      ...ticket.messages,
      {
        id: event.message_id,
        sender_type: event.sender_type,
        text: event.text,
        has_image: event.has_image,
        ...(event.image_ids === undefined ? {} : { image_ids: event.image_ids }),
        created_at: event.created_at,
      },
    ],
  };
}
