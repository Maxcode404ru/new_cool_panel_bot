const UNITS = ["B", "KB", "MB", "GB", "TB", "PB"] as const;

export function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 MB";
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), UNITS.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${value.toFixed(exponent === 0 ? 0 : 1)} ${UNITS[exponent]}`;
}

export function formatDate(iso: string, locale: "ru" | "en"): string {
  return new Date(iso).toLocaleDateString(locale === "ru" ? "ru-RU" : "en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
}

export function formatDays(days: number, locale: "ru" | "en"): string {
  const normalized = Math.max(0, Math.round(days));
  if (locale === "en") {
    return `${normalized} ${normalized === 1 ? "day" : "days"}`;
  }
  const form = new Intl.PluralRules("ru-RU").select(normalized);
  const unit = form === "one" ? "день" : form === "few" ? "дня" : "дней";
  return `${normalized} ${unit}`;
}

export function formatDateTime(iso: string, locale: "ru" | "en"): string {
  return new Date(iso).toLocaleString(locale === "ru" ? "ru-RU" : "en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

// Fixed "HH:MM DD.MM.YYYY" order regardless of locale (device last-activity label).
export function formatTimeDate(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
}

export function formatNewsDateTime(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())} | ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
}

export function daysUntil(iso: string): number {
  const diffMs = new Date(iso).getTime() - Date.now();
  return Math.max(0, Math.ceil(diffMs / (1000 * 60 * 60 * 24)));
}

export function formatCurrency(
  amount: number | string,
  locale: "ru" | "en",
  usdRubRate: number | string | null | undefined
): string {
  const value = typeof amount === "string" ? parseFloat(amount) : amount;
  if (locale === "ru") {
    return `${value.toFixed(2)} ₽`;
  }
  const rate = typeof usdRubRate === "string" ? parseFloat(usdRubRate) : usdRubRate;
  if (!rate || !Number.isFinite(rate) || rate <= 0) {
    return `${value.toFixed(2)} ₽`;
  }
  return `$${(value / rate).toFixed(2)}`;
}

export function formatRub(amount: number | string): string {
  const value = typeof amount === "string" ? parseFloat(amount) : amount;
  return `${value.toFixed(2)} ₽`;
}

export function formatUptime(seconds: number, locale: "ru" | "en"): string {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (locale === "ru") {
    if (days > 0) return `${days} дн. ${hours} ч.`;
    if (hours > 0) return `${hours} ч. ${minutes} мин.`;
    return `${minutes} мин.`;
  }
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

export function formatDuration(seconds: number, locale: "ru" | "en"): string {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  if (locale === "ru") {
    if (hours > 0) return `${hours} ч. ${minutes} мин.`;
    if (minutes > 0) return `${minutes} мин.`;
    return `${secs} сек.`;
  }
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m`;
  return `${secs}s`;
}
