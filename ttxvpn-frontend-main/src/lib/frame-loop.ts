export type FrameCallback = (timestamp: number, deltaSeconds: number) => void;

export interface FrameLoopOptions {
  fps: number;
  idleFps?: number;
  maxDeltaSeconds?: number;
}

export interface FrameLoopEnvironment {
  now(): number;
  requestFrame(callback: (timestamp: number) => void): number;
  cancelFrame(id: number): void;
  setTimer(callback: () => void, delayMs: number): unknown;
  clearTimer(id: unknown): void;
  isIdle(): boolean;
}

const DEFAULT_MAX_DELTA_SECONDS = 0.1;
const TIMER_SLACK_MS = 12;
const FRAME_TOLERANCE_MS = 4;

export function frameIntervalMs(fps: number): number {
  return 1000 / Math.max(1, fps);
}

export function nextFrameDelayMs(intervalMs: number, lastFrameAt: number | null, now: number): number {
  if (lastFrameAt === null) return 0;
  return Math.max(0, intervalMs - (now - lastFrameAt) - TIMER_SLACK_MS);
}

export function isFrameDue(intervalMs: number, lastFrameAt: number | null, timestamp: number): boolean {
  return lastFrameAt === null || timestamp - lastFrameAt >= intervalMs - FRAME_TOLERANCE_MS;
}

function browserEnvironment(): FrameLoopEnvironment {
  return {
    now: () => performance.now(),
    requestFrame: (callback) => window.requestAnimationFrame(callback),
    cancelFrame: (id) => window.cancelAnimationFrame(id),
    setTimer: (callback, delayMs) => window.setTimeout(callback, delayMs),
    clearTimer: (id) => window.clearTimeout(id as number),
    isIdle: () => document.visibilityState !== "visible" || !document.hasFocus(),
  };
}

export function startFrameLoop(
  onFrame: FrameCallback,
  options: FrameLoopOptions,
  env: FrameLoopEnvironment = browserEnvironment(),
): () => void {
  const idleFps = options.idleFps ?? options.fps;
  const maxDelta = options.maxDeltaSeconds ?? DEFAULT_MAX_DELTA_SECONDS;
  let lastFrameAt: number | null = null;
  let frameId: number | null = null;
  let timerId: unknown = null;
  let stopped = false;
  let intervalMs = frameIntervalMs(options.fps);

  function run(timestamp: number) {
    frameId = null;
    if (stopped) return;
    if (!isFrameDue(intervalMs, lastFrameAt, timestamp)) {
      frameId = env.requestFrame(run);
      return;
    }
    const deltaSeconds = lastFrameAt === null ? 0 : Math.min(maxDelta, Math.max(0, (timestamp - lastFrameAt) / 1000));
    lastFrameAt = timestamp;
    onFrame(timestamp, deltaSeconds);
    schedule();
  }

  function schedule() {
    if (stopped) return;
    intervalMs = frameIntervalMs(env.isIdle() ? idleFps : options.fps);
    const delay = nextFrameDelayMs(intervalMs, lastFrameAt, env.now());
    timerId = env.setTimer(() => {
      timerId = null;
      if (!stopped) frameId = env.requestFrame(run);
    }, delay);
  }

  frameId = env.requestFrame(run);

  return () => {
    stopped = true;
    if (frameId !== null) env.cancelFrame(frameId);
    if (timerId !== null) env.clearTimer(timerId);
  };
}
