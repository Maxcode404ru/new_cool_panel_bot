import { prepareSupportMessageForm } from "./support.ts";

export type SupportMessageProxyResult<T> =
  | { ok: true; value: T }
  | { ok: false; error: "invalid_body" | "too_many_images" };

export async function forwardSupportMessage<T>(
  incoming: FormData,
  multipleImagesEnabled: boolean,
  send: (form: FormData) => Promise<T>,
): Promise<SupportMessageProxyResult<T>> {
  const prepared = prepareSupportMessageForm(incoming, multipleImagesEnabled);
  if (!prepared.ok) return prepared;
  return { ok: true, value: await send(prepared.form) };
}
