export function hasPendingTicketReply(
  status: string,
  messages: ReadonlyArray<{ sender_type: string }>,
  expectedSender: "user" | "admin",
): boolean {
  return status === "open" && messages[messages.length - 1]?.sender_type === expectedSender;
}
