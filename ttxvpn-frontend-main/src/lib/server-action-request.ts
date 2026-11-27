export function isServerActionRequest(request: {
  method: string;
  headers: { get(name: string): string | null };
}): boolean {
  return request.method === "POST" && request.headers.get("next-action") !== null;
}
