import {
  TURNSTILE_CLIENT_CONTEXT_HEADER,
  TURNSTILE_CLEARANCE_HEADER,
  TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
  TURNSTILE_UI_CONTEXT_HEADER,
} from "./turnstile.ts";

export const INTERNAL_CLIENT_IP_HEADER = "x-twentur-client-ip";
export const INTERNAL_FORWARDED_PROTO_HEADER = "x-twentur-forwarded-proto";
export const INTERNAL_FORWARDED_HOST_HEADER = "x-twentur-forwarded-host";
export const INTERNAL_UI_CONTEXT_HEADER = TURNSTILE_UI_CONTEXT_HEADER;
export const INTERNAL_CLIENT_CONTEXT_HEADER = TURNSTILE_CLIENT_CONTEXT_HEADER;

export const OUTBOUND_FORWARDING_HEADERS = [
  "x-forwarded-for",
  "x-real-ip",
  "x-forwarded-proto",
  "x-forwarded-host",
] as const;

export const OUTBOUND_REQUEST_CONTEXT_HEADERS = [
  ...OUTBOUND_FORWARDING_HEADERS,
  TURNSTILE_UI_CONTEXT_HEADER,
  TURNSTILE_CLIENT_CONTEXT_HEADER,
  TURNSTILE_CLEARANCE_HEADER,
] as const;

interface HeaderReader {
  get(name: string): string | null;
}

export interface RequestForwardingContext {
  clientIp: string | null;
  proto: "http" | "https" | null;
  host: string | null;
}

function firstHeaderValue(value: string | null): string | null {
  const first = value?.split(",", 1)[0]?.trim();
  return first || null;
}

function isValidIpv4(value: string): boolean {
  const parts = value.split(".");
  return parts.length === 4 && parts.every((part) => {
    if (!/^\d{1,3}$/.test(part)) return false;
    const number = Number(part);
    return number >= 0 && number <= 255;
  });
}

function isValidIpv6(value: string): boolean {
  const normalized = value.startsWith("[") && value.endsWith("]") ? value.slice(1, -1) : value;
  if (!normalized.includes(":") || normalized.includes("%")) return false;

  const compressionIndex = normalized.indexOf("::");
  const hasCompression = compressionIndex >= 0;
  if (hasCompression && compressionIndex !== normalized.lastIndexOf("::")) return false;

  const groups = normalized.split(":");
  let groupCount = 0;
  for (const [index, group] of groups.entries()) {
    if (!group) continue;
    if (group.includes(".")) {
      if (index !== groups.length - 1 || !isValidIpv4(group)) return false;
      groupCount += 2;
      continue;
    }
    if (!/^[0-9a-fA-F]{1,4}$/.test(group)) return false;
    groupCount += 1;
  }

  return hasCompression ? groupCount < 8 : groupCount === 8;
}

export function normalizeIpAddress(value: string | null): string | null {
  const candidate = firstHeaderValue(value);
  if (!candidate) return null;
  const normalized = candidate.startsWith("[") && candidate.endsWith("]")
    ? candidate.slice(1, -1)
    : candidate;
  return isValidIpv4(normalized) || isValidIpv6(normalized) ? normalized : null;
}

export function normalizeForwardedProtocol(value: string | null): "http" | "https" | null {
  const candidate = firstHeaderValue(value)?.toLowerCase();
  return candidate === "http" || candidate === "https" ? candidate : null;
}

export function normalizeForwardedHost(value: string | null): string | null {
  const candidate = firstHeaderValue(value);
  if (!candidate || candidate.length > 255 || /[\s\r\n/\\?#@]/.test(candidate)) return null;

  try {
    const parsed = new URL(`http://${candidate}`);
    return parsed.hostname ? candidate : null;
  } catch {
    return null;
  }
}

export function getRequestForwardingContext(request: Request): RequestForwardingContext {
  const clientIp = normalizeIpAddress(request.headers.get("x-forwarded-for"))
    ?? normalizeIpAddress(request.headers.get("x-real-ip"));

  let requestProtocol: "http" | "https" | null = null;
  try {
    const protocol = new URL(request.url).protocol.slice(0, -1);
    requestProtocol = normalizeForwardedProtocol(protocol);
  } catch {
    // Use the reverse-proxy header when the internal request URL is malformed.
  }

  return {
    clientIp,
    proto: normalizeForwardedProtocol(request.headers.get("x-forwarded-proto")) ?? requestProtocol,
    host: normalizeForwardedHost(request.headers.get("x-forwarded-host"))
      ?? normalizeForwardedHost(request.headers.get("host")),
  };
}

export function buildBackendForwardingHeaders(source: HeaderReader): Record<string, string> {
  const headers: Record<string, string> = {};
  const clientIp = normalizeIpAddress(source.get(INTERNAL_CLIENT_IP_HEADER));
  if (clientIp) {
    headers["X-Forwarded-For"] = clientIp;
    headers["X-Real-IP"] = clientIp;
  }

  const proto = normalizeForwardedProtocol(source.get(INTERNAL_FORWARDED_PROTO_HEADER));
  if (proto) headers["X-Forwarded-Proto"] = proto;

  const host = normalizeForwardedHost(source.get(INTERNAL_FORWARDED_HOST_HEADER));
  if (host) headers["X-Forwarded-Host"] = host;

  if (source.get(INTERNAL_UI_CONTEXT_HEADER) === "1") {
    headers["X-Twentur-UI-Context"] = "1";
  }

  if (source.get(INTERNAL_CLIENT_CONTEXT_HEADER) === TURNSTILE_TELEGRAM_MINI_APP_CONTEXT) {
    headers["X-Twentur-Client-Context"] = TURNSTILE_TELEGRAM_MINI_APP_CONTEXT;
  }

  return headers;
}
