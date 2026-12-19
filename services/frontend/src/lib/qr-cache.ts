export const QR_CACHE_LIMIT = 16;

const cache = new Map<string, string>();

export function readQrCache(url: string): string | null {
  return cache.get(url) ?? null;
}

export function writeQrCache(url: string, dataUrl: string): void {
  cache.delete(url);
  cache.set(url, dataUrl);
  if (cache.size > QR_CACHE_LIMIT) {
    const oldest = cache.keys().next().value;
    if (oldest !== undefined) cache.delete(oldest);
  }
}

export function clearQrCache(): void {
  cache.clear();
}
