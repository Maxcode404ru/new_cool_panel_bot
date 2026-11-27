import type { PaymentDisplayStatus } from "./payment-status.ts";
import { parsePaymentUuid } from "./payment-page.ts";

export const PAYMENT_PROVIDER_LINKS_STORAGE_KEY = "twentur-payment-provider-links";
const MAX_STORED_LINKS = 20;

type LinkStorage = Pick<Storage, "getItem" | "setItem">;
interface StoredLink {
  url: string;
  /** Not yet auto-opened: set on creation, cleared by the first /pay/{uuid} visit. */
  open: boolean;
}

/** HTTPS provider checkout URL without credentials; anything else is never opened. */
export function providerPaymentUrl(value: unknown): string | null {
  if (typeof value !== "string" || value.length > 4096) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

/** Only an unpaid invoice with a live link sends the user to the provider. */
export function shouldOpenProviderPage(status: PaymentDisplayStatus, linkExpired: boolean): boolean {
  return status === "waiting" && !linkExpired;
}

function readLinks(storage: LinkStorage): Array<[string, StoredLink]> {
  try {
    const parsed: unknown = JSON.parse(storage.getItem(PAYMENT_PROVIDER_LINKS_STORAGE_KEY) ?? "{}");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return [];
    return Object.entries(parsed).flatMap(([id, item]): Array<[string, StoredLink]> => {
      const url = providerPaymentUrl((item as { url?: unknown } | null)?.url);
      return parsePaymentUuid(id) === id && url ? [[id, { url, open: (item as { open?: unknown }).open === true }]] : [];
    });
  } catch {
    return [];
  }
}

function writeLinks(storage: LinkStorage, links: Array<[string, StoredLink]>) {
  try {
    storage.setItem(PAYMENT_PROVIDER_LINKS_STORAGE_KEY, JSON.stringify(Object.fromEntries(links.slice(-MAX_STORED_LINKS))));
  } catch {
    return;
  }
}

/** Keeps a creation or history link for this tab so /pay/{uuid} can open it once. */
export function rememberProviderPayment(storage: LinkStorage, paymentUuid: string, value: unknown) {
  const url = providerPaymentUrl(value);
  const id = parsePaymentUuid(paymentUuid);
  if (!url || !id) return;
  writeLinks(storage, [...readLinks(storage).filter(([key]) => key !== id), [id, { url, open: true }]]);
}

/** Returns the stored link and whether this is its first visit; the auto-open flag is consumed either way. */
export function claimProviderPayment(storage: LinkStorage, paymentUuid: string): { url: string | null; autoOpen: boolean } {
  const links = readLinks(storage);
  const id = parsePaymentUuid(paymentUuid);
  const link = links.find(([key]) => key === id)?.[1];
  if (!link) return { url: null, autoOpen: false };
  if (link.open) writeLinks(storage, links.map(([key, item]): [string, StoredLink] => [key, key === id ? { ...item, open: false } : item]));
  return { url: link.url, autoOpen: link.open };
}
