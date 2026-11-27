import { buildBackendUrl } from "./api/backend-url.ts";
import { fetchBackend } from "./api/backend-dispatcher.ts";

const MAX_BUFFER_LINES = 5_000;
const MAX_REPORT_LINES = 5_000;
const MAX_LINE_CHARS = 8_000;
const MAX_BODY_BYTES = 2 * 1024 * 1024;
const REPORT_INTERVAL_MS = 5 * 60_000;
const REPORT_TIMEOUT_MS = 5_000;
const LOGGER_NAME = "console";
const IGNORED_PREFIX = "[warning-report]";
const INSTALLED = Symbol.for("twentur.frontendWarningReporter");

interface CapturedWarning {
  text: string;
  createdAt: string;
}

export class WarningBuffer {
  private lines: CapturedWarning[] = [];
  private dropped = 0;

  add(text: string, createdAt = new Date().toISOString()): void {
    const line = sanitizeWarningText(text);
    if (!line) return;
    if (this.lines.length >= MAX_BUFFER_LINES) {
      this.lines.shift();
      this.dropped += 1;
    }
    this.lines.push({ text: line, createdAt });
  }

  snapshot(): { warnings: CapturedWarning[]; dropped: number } {
    return { warnings: [...this.lines], dropped: this.dropped };
  }

  acknowledge(warnings: CapturedWarning[], dropped: number): void {
    if (warnings.length === 0 && dropped === 0) return;
    const accepted = new Set(warnings);
    this.lines = this.lines.filter((line) => !accepted.has(line));
    this.dropped = Math.max(0, this.dropped - dropped);
  }

  clear(): void {
    this.lines = [];
    this.dropped = 0;
  }
}

const REDACTIONS: Array<[RegExp, string]> = [
  [/Bearer\s+[A-Za-z0-9._~+\/=-]+/gi, "Bearer [redacted]"],
  [/\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g, "[redacted-jwt]"],
  [/"(authorization|cookie|set-cookie|token|access_token|refresh_token|secret|password|api[_-]?key|jwt|session)"\s*:\s*"[^"]*"/gi, '"$1":"[redacted]"'],
  [/([?&](?:token|access_token|refresh_token|code|state|key|secret|password)=)[^&\s]+/gi, "$1[redacted]"],
  [/\b(authorization|cookie|set-cookie|token|access_token|refresh_token|secret|password|api[_-]?key|jwt|session)\b\s*[:=]\s*(?!Bearer\b)[^\s,;&]+/gi, "$1=[redacted]"],
];

/** Removes control characters and credential-shaped values before filing a warning. */
export function sanitizeWarningText(value: unknown): string {
  if (typeof value !== "string") return "";
  let text = value.replace(/[\u0000-\u001f\u007f]+/g, " ").trim();
  for (const [pattern, replacement] of REDACTIONS) text = text.replace(pattern, replacement);
  return text.length > MAX_LINE_CHARS ? `${text.slice(0, MAX_LINE_CHARS - 1)}…` : text;
}

function warningText(args: unknown[]): string {
  return args.map((arg) => {
    if (typeof arg === "string") return arg;
    if (arg instanceof Error) return `${arg.name}: ${arg.message}`;
    if (arg === null || arg === undefined) return String(arg);
    try {
      return JSON.stringify(arg);
    } catch {
      return String(arg);
    }
  }).join(" ");
}

function warningCounts(warnings: CapturedWarning[]): Record<string, number> {
  if (warnings.length === 0) return {};
  return { [LOGGER_NAME]: warnings.length };
}

function payloadSize(payload: unknown): number {
  return new TextEncoder().encode(JSON.stringify(payload)).length;
}

export function warningPayload(warnings: CapturedWarning[], dropped: number): Record<string, unknown> {
  return {
    service: "frontend",
    window_started_at: warnings[0]?.createdAt,
    window_ended_at: warnings[warnings.length - 1]?.createdAt,
    warning_counts: warningCounts(warnings),
    warnings: warnings.map((warning) => warning.text),
    dropped_lines: dropped,
  };
}

export function warningBatches(
  warnings: CapturedWarning[],
  dropped: number,
): Array<{ warnings: CapturedWarning[]; payload: Record<string, unknown> }> {
  const batches: Array<{ warnings: CapturedWarning[]; payload: Record<string, unknown> }> = [];
  let current: CapturedWarning[] = [];

  for (const warning of warnings.slice(0, MAX_REPORT_LINES)) {
    const candidate = [...current, warning];
    const candidatePayload = warningPayload(candidate, dropped);
    if (current.length > 0 && payloadSize(candidatePayload) > MAX_BODY_BYTES) {
      const batchDropped = batches.length === 0 ? dropped : 0;
      batches.push({ warnings: current, payload: warningPayload(current, batchDropped) });
      current = [warning];
    } else {
      current = candidate;
    }
  }
  if (current.length > 0) {
    const batchDropped = batches.length === 0 ? dropped : 0;
    batches.push({ warnings: current, payload: warningPayload(current, batchDropped) });
  }
  return batches;
}

function backendErrorsUrl(): string {
  const backendUrl = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8080";
  return buildBackendUrl(backendUrl, "/system/errors");
}

async function deliver(payload: Record<string, unknown>): Promise<Response | null> {
  const internalKey = process.env.INTERNAL_API_KEY?.trim();
  if (!internalKey) return null;

  return fetchBackend(backendErrorsUrl(), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Internal-Key": internalKey,
    },
    body: JSON.stringify(payload),
    cache: "no-store",
    signal: AbortSignal.timeout(REPORT_TIMEOUT_MS),
  });
}

export interface FrontendWarningReporter {
  flush: () => Promise<boolean>;
  stop: () => void;
}

/**
 * Buffers server-side warnings and sends them to the backend service log.
 * Only warnings are captured; errors continue to use the existing process log.
 */
export function installFrontendWarningReporter(options: {
  logger?: Pick<Console, "warn">;
  intervalMs?: number;
} = {}): FrontendWarningReporter {
  const logger = options.logger ?? console;
  const target = logger as Pick<Console, "warn"> & { [INSTALLED]?: true };
  const buffer = new WarningBuffer();
  const originalWarn = logger.warn.bind(logger);
  let flushing = false;

  if (!target[INSTALLED]) {
    target[INSTALLED] = true;
    logger.warn = (...args: unknown[]) => {
      const text = warningText(args);
      if (text && !text.startsWith(IGNORED_PREFIX)) buffer.add(text);
      originalWarn(...args);
    };
  }

  async function flush(): Promise<boolean> {
    if (flushing) return false;
    flushing = true;
    try {
      const { warnings, dropped } = buffer.snapshot();
      if (warnings.length === 0) return true;

      for (const batch of warningBatches(warnings, dropped)) {
        let response: Response | null;
        try {
          response = await deliver(batch.payload);
        } catch (error) {
          originalWarn(`${IGNORED_PREFIX} delivery failed: ${error instanceof Error ? error.name : "Error"}`);
          return false;
        }

        if (response === null) {
          originalWarn(`${IGNORED_PREFIX} INTERNAL_API_KEY is not configured; warning report skipped`);
          return false;
        }
        const batchDropped = Number(batch.payload.dropped_lines ?? 0);
        if (!response.ok) {
          if (response.status >= 400 && response.status < 500 && response.status !== 408 && response.status !== 429) {
            originalWarn(`${IGNORED_PREFIX} backend rejected warning report with HTTP ${response.status}; dropping batch`);
            buffer.acknowledge(batch.warnings, batchDropped);
            continue;
          }
          originalWarn(`${IGNORED_PREFIX} backend returned HTTP ${response.status}; retrying later`);
          return false;
        }
        buffer.acknowledge(batch.warnings, batchDropped);
      }
      return true;
    } finally {
      flushing = false;
    }
  }

  const timer = setInterval(() => void flush(), options.intervalMs ?? REPORT_INTERVAL_MS);
  timer.unref?.();

  return {
    flush,
    stop: () => {
      clearInterval(timer);
      if (target[INSTALLED]) {
        logger.warn = originalWarn;
        delete target[INSTALLED];
      }
    },
  };
}
