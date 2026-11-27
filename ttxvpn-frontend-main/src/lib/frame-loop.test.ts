import assert from "node:assert/strict";
import test from "node:test";
import { frameIntervalMs, isFrameDue, nextFrameDelayMs, startFrameLoop, type FrameLoopEnvironment } from "./frame-loop.ts";

function createFakeEnvironment() {
  let now = 0;
  let idle = false;
  let nextId = 1;
  const frames = new Map<number, (timestamp: number) => void>();
  const timers = new Map<number, { at: number; callback: () => void }>();

  const env: FrameLoopEnvironment = {
    now: () => now,
    requestFrame: (callback) => {
      const id = nextId++;
      frames.set(id, callback);
      return id;
    },
    cancelFrame: (id) => {
      frames.delete(id);
    },
    setTimer: (callback, delayMs) => {
      const id = nextId++;
      timers.set(id, { at: now + delayMs, callback });
      return id;
    },
    clearTimer: (id) => {
      timers.delete(id as number);
    },
    isIdle: () => idle,
  };

  function advanceTo(target: number, vsyncMs: number) {
    while (now < target) {
      now = Math.min(target, now + vsyncMs);
      for (const [id, timer] of [...timers]) {
        if (timer.at <= now) {
          timers.delete(id);
          timer.callback();
        }
      }
      const pending = [...frames];
      frames.clear();
      for (const [, callback] of pending) callback(now);
    }
  }

  return {
    env,
    advanceTo,
    setIdle: (value: boolean) => {
      idle = value;
    },
    pendingWork: () => frames.size + timers.size,
  };
}

test("frame interval is derived from fps and guards invalid values", () => {
  assert.equal(frameIntervalMs(50), 20);
  assert.equal(frameIntervalMs(0), 1000);
});

test("first frame runs immediately and later frames wait for the interval", () => {
  assert.equal(nextFrameDelayMs(100, null, 0), 0);
  assert.equal(nextFrameDelayMs(100, 0, 10), 78);
  assert.equal(nextFrameDelayMs(100, 0, 200), 0);
  assert.equal(isFrameDue(100, 0, 90), false);
  assert.equal(isFrameDue(100, 0, 97), true);
});

test("frame loop caps a high refresh display to the requested fps", () => {
  const fake = createFakeEnvironment();
  let frames = 0;
  const stop = startFrameLoop(() => {
    frames += 1;
  }, { fps: 30 }, fake.env);

  fake.advanceTo(1000, 1000 / 144);
  stop();

  assert.ok(frames >= 27 && frames <= 32, `expected about 30 frames, got ${frames}`);
});

test("frame loop drops to idle fps when the page is not focused", () => {
  const fake = createFakeEnvironment();
  fake.setIdle(true);
  let frames = 0;
  const stop = startFrameLoop(() => {
    frames += 1;
  }, { fps: 30, idleFps: 10 }, fake.env);

  fake.advanceTo(1000, 1000 / 60);
  stop();

  assert.ok(frames >= 9 && frames <= 12, `expected about 10 frames, got ${frames}`);
});

test("frame loop clamps delta after a long pause and stops cleanly", () => {
  const fake = createFakeEnvironment();
  const deltas: number[] = [];
  const stop = startFrameLoop((_, delta) => {
    deltas.push(delta);
  }, { fps: 30, maxDeltaSeconds: 0.1 }, fake.env);

  fake.advanceTo(100, 16);
  fake.advanceTo(5100, 5000);
  stop();
  const framesAfterStop = deltas.length;
  fake.advanceTo(6000, 16);

  assert.equal(deltas[0], 0);
  assert.equal(deltas.at(-1), 0.1);
  assert.ok(deltas.every((delta) => delta <= 0.1));
  assert.equal(deltas.length, framesAfterStop);
  assert.equal(fake.pendingWork(), 0);
});
