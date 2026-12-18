const REFERENCE_WIDTH = 1440;
const REFERENCE_HEIGHT = 900;
const REFERENCE_STAR_COUNT = 180;
const MIN_STAR_COUNT = 24;
const MAX_STAR_COUNT = 480;

const STAR_DENSITY = REFERENCE_STAR_COUNT / (REFERENCE_WIDTH * REFERENCE_HEIGHT);

export function starCountForViewport(width: number, height: number): number {
  const area = Math.max(1, width) * Math.max(1, height);
  return Math.min(
    MAX_STAR_COUNT,
    Math.max(MIN_STAR_COUNT, Math.round(area * STAR_DENSITY)),
  );
}

export const STARFIELD_FPS = 30;
export const STARFIELD_IDLE_FPS = 12;

const SPRITE_RADIUS_STEP = 0.1;

export function starSpriteRadius(radius: number): number {
  const quantized = Math.round(radius / SPRITE_RADIUS_STEP) * SPRITE_RADIUS_STEP;
  return Math.max(SPRITE_RADIUS_STEP, Number(quantized.toFixed(1)));
}
