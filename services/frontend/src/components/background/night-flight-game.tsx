"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { fitCanvasToParent } from "@/lib/canvas-scene";
import { buttonVariants } from "@/components/ui/button";
import { maybeSaveDistance, maybeSaveTime, readRecords } from "@/lib/game-records";
import { siteCanvasFont } from "@/lib/branding-fonts";
import type { Translations } from "@/lib/i18n";
import {
  type RandomSource,
  type SpeedProgressState,
  type HeightBand,
  type VerticalBand,
  type DifficultyProfile,
  type Interval,
  initialSpeedProgress,
  advanceSpeedProgress,
  speedMultiplierForLevel,
  MAX_SPEED_MULTIPLIER,
  clampDelta,
  difficultyProfileForDistance,
  applyMobileAdjustments,
  computeMinGapPx,
  randomizeGap,
  reactionTimeOk,
  sustainedClimbRatePxS,
  reachableMinY,
  reachableMaxY,
  validateReachability,
  chooseNearestInterval,
  computeTowerBox,
  altitudeIsSafeAgainstIntervals,
  pickHeightBand,
  pickVerticalBand,
  fracForBand,
  pickTowerVariant,
  pickEnemyAltitudeBandIndex,
  pickEnemyRelativeSpeed,
  choosePattern,
} from "@/lib/night-flight-director";

// ── Types ──────────────────────────────────────────────────────────────────

interface Plane {
  y: number;
  vy: number;
  rotation: number;
}

interface Tower {
  x: number;
  y: number;
  width: number; // widest point (== the sprite crop's natural width)
  height: number;
  variant: 0 | 1 | 2;
  crownHeight: number;
  crownWidth: number;
  crownOffsetX: number;
  antennaHeight: number;
  antennaWidth: number;
  antennaOffsetX: number;
  midLight: boolean;
  lightPhase: number;
  floating: boolean; // bottom edge does not sit at groundY — drives the subtle ambient-separation treatment
}

interface Enemy {
  x: number;
  y: number;
  hitHalfW: number;
  hitHalfH: number;
  drawW: number;
  drawH: number;
  relSpeedPxS: number; // small per-spawn variation on top of world scroll — see docs/frontend/design-system/night-flight.md
}

interface Building {
  x: number;
  width: number;
  height: number;
}

type QueuedSpawn =
  | { kind: "tower"; top: number; height: number; width: number; variant: 0 | 1 | 2; gapAfter: number }
  | { kind: "enemy"; altBandIndex: number; relSpeedPxS: number; gapAfter: number };

interface TrailSample {
  x: number;
  y: number;
}

// Test-only state snapshot exposed on window in debug mode — see update()
// below. Not read by any production code path.
interface NightFlightDebugSnapshot {
  distanceM: number;
  speedLevel: number;
  speedMultiplier: number;
  worldSpeedPxS: number;
  towerCount: number;
  enemyCount: number;
  spawnQueueLength: number;
  elapsedMs: number;
  running: boolean;
  lastRejectedReachability: number;
}

interface RunResult {
  distanceM: number;
  timeMs: number;
  bestDistanceM: number;
  bestTimeMs: number;
  distanceRecord: boolean;
  timeRecord: boolean;
}

interface NightFlightGameProps {
  t: Translations["service_unavailable"];
  frozen: boolean;
  onStart?: () => void;
}

// ── Assets ─────────────────────────────────────────────────────────────────

interface SpriteDef {
  src: string;
  srcRect: { sx: number; sy: number; sw: number; sh: number };
}

const PLAYER_SPRITE: SpriteDef = {
  src: "/night-flight/player-aircraft.svg",
  srcRect: { sx: 63.2, sy: 249.6, sw: 674.4, sh: 300.8 },
};
const ENEMY_SPRITE: SpriteDef = {
  src: "/night-flight/enemy-aircraft.svg",
  srcRect: { sx: 158.4, sy: 214.4, sw: 484, sh: 371.2 },
};

interface TowerVariantConfig {
  src: string;
  srcRect: { sx: number; sy: number; sw: number; sh: number };
  aspect: number; // natural width:height of the cropped silhouette
  antennaHeightFrac: number;
  antennaWidthFrac: number;
  crownHeightFrac: number;
  crownWidthFrac: number;
}

const TOWER_VARIANTS: TowerVariantConfig[] = [
  {
    // Tiered spire tower — thin antenna, narrower cap, wide base.
    src: "/night-flight/skyscraper-a.svg",
    srcRect: { sx: 246.9, sy: 0, sw: 304.7, sh: 800 },
    aspect: 0.381,
    antennaHeightFrac: 0.12,
    antennaWidthFrac: 0.045,
    crownHeightFrac: 0.38,
    crownWidthFrac: 0.75,
  },
  {
    // Plain slab — near-constant width, small roof cap.
    src: "/night-flight/skyscraper-b.svg",
    srcRect: { sx: 212.5, sy: 0, sw: 373.4, sh: 800 },
    aspect: 0.467,
    antennaHeightFrac: 0.05,
    antennaWidthFrac: 0.08,
    crownHeightFrac: 0.1,
    crownWidthFrac: 0.5,
  },
  {
    // Slab with rooftop equipment deck — slightly taller crown.
    src: "/night-flight/skyscraper-c.svg",
    srcRect: { sx: 181.25, sy: 0, sw: 435.9, sh: 800 },
    aspect: 0.545,
    antennaHeightFrac: 0.05,
    antennaWidthFrac: 0.1,
    crownHeightFrac: 0.15,
    crownWidthFrac: 0.6,
  },
];

const ASSET_SOURCES = [PLAYER_SPRITE.src, ENEMY_SPRITE.src, ...TOWER_VARIANTS.map((v) => v.src)];

// ── Tuning ─────────────────────────────────────────────────────────────────

const REFERENCE_HEIGHT = 720; // physics tuned against this, scaled to actual viewport
const GROUND_MARGIN = 34;
const CEILING_MARGIN = 20; // soft correction boundary — never lethal, see §6
const GRAVITY_PX_S2 = 1500;
const FLAP_VY_PX_S = -430;
const MAX_FALL_VY_PX_S = 900;
const BASE_METERS_PER_SECOND = 12;
const BASE_WORLD_PX_PER_SECOND = 190;
const MAX_DT = 0.1; // clamp after a background-tab suspension
const TOAST_DURATION_MS = 1500;

const BASE_GAP_TOWER_PX = 150;
const BASE_GAP_ENEMY_PX = 190;

const ASSUMED_FLAP_INTERVAL_S = 0.22;

const VERTICAL_SAFETY_CLEARANCE_PX = 26;
const MOBILE_CLEARANCE_MULTIPLIER = 1.3; // mobile has less reaction space — see night-flight-director.ts applyMobileAdjustments

const TOP_BAND_CLEARANCE_PX = 26;

const SKYLINE_BUILDING_COUNT = 14;
const SKYLINE_PARALLAX = 0.35;

const TRAIL_LENGTH = 7;
const TRAIL_SAMPLE_MS = 28;
const TRAIL_DX = 5;

// Player: ~1.75x the old hand-drawn footprint, at the real sprite's aspect
// ratio (measured from its sanitized SVG's visible-ink bounding box).
const PLANE_DRAW_H = 44;
const PLANE_DRAW_W = 99;
const PLANE_HULL_W_FRAC = 0.68; // forgiving inset — excludes wingtip/tail extremities
const PLANE_HULL_H_FRAC = 0.75;

const ENEMY_DRAW_H = 40;
const ENEMY_DRAW_W = 52;
const ENEMY_HULL_W_FRAC = 0.7;
const ENEMY_HULL_H_FRAC = 0.75;
const ENEMY_ROTATION_RAD = Math.PI;
const ENEMY_SAFETY_MARGIN_PX = 22;
const ENEMY_ALTITUDE_RETRY_OFFSETS = [0.5, 0.2, 0.8]; // fractions within the chosen band, tried in order
const ENEMY_MAX_COUNT = 1;
const MOBILE_WIDTH_BREAKPOINT = 640;

// Header content bounds: max-w-6xl (1152px) centered, px-4 (16px) below the
// sm breakpoint (640px), px-6 (24px) at/above it — mirrors src/components/layout/header.tsx.
const HEADER_MAX_WIDTH = 1152;
const HEADER_PAD_NARROW = 16;
const HEADER_PAD_WIDE = 24;
const HEADER_BREAKPOINT = 640;

function headerContentBounds(viewportWidth: number): { left: number; right: number } {
  const pad = viewportWidth >= HEADER_BREAKPOINT ? HEADER_PAD_WIDE : HEADER_PAD_NARROW;
  const boxWidth = Math.min(HEADER_MAX_WIDTH, viewportWidth);
  const boxLeft = (viewportWidth - boxWidth) / 2;
  return { left: boxLeft + pad, right: viewportWidth - boxLeft - pad };
}

function formatDistance(m: number): string {
  if (!Number.isFinite(m) || m < 0) return "—";
  return Math.floor(m).toLocaleString("en-US");
}

function formatTime(ms: number): string {
  const totalSeconds = Math.floor(ms / 1000);
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function loadSprite(src: string): HTMLImageElement {
  const img = new Image();
  img.decoding = "async";
  img.src = src;
  return img;
}

function spriteReady(img: HTMLImageElement | undefined): img is HTMLImageElement {
  return !!img && img.complete && img.naturalWidth > 0;
}

export function NightFlightGame({ t, frozen, onStart }: NightFlightGameProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [gameOver, setGameOver] = useState(false);
  const [lastResult, setLastResult] = useState<RunResult | null>(null);
  const resetRef = useRef<() => void>(() => {});

  const frozenRef = useRef(frozen);
  frozenRef.current = frozen;
  const onStartRef = useRef(onStart);
  onStartRef.current = onStart;

  useEffect(() => {
    if (!canvasRef.current) return;
    const canvas: HTMLCanvasElement = canvasRef.current;
    const maybeCtx = canvas.getContext("2d");
    if (!maybeCtx) return;
    const ctx: CanvasRenderingContext2D = maybeCtx;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const debugCollision =
      process.env.NODE_ENV !== "production" &&
      new URLSearchParams(window.location.search).get("debug") === "1";

    // ── Assets — loaded/decoded once, reused every frame via drawImage ────
    // No per-frame SVG parsing: the browser rasterizes each Image on load,
    // and drawImage from then on is a plain cached-bitmap blit.
    const images: Record<string, HTMLImageElement> = {};
    for (const src of ASSET_SOURCES) images[src] = loadSprite(src);

    let rafId = 0;
    let lastTs = 0;
    let suspended = false;

    let width = 0;
    let height = 0;
    let scale = 1;
    let groundY = 0;
    let ceilingY = 0;
    let planeX = 0;
    let contentLeft = 16;
    let contentRight = 16;
    let isMobileWidth = false;

    const plane: Plane = { y: 0, vy: 0, rotation: 0 };
    let towers: Tower[] = [];
    let trail: TrailSample[] = [];
    let trailSampleAcc = 0;

    let enemies: Enemy[] = [];

    // ── Obstacle director state (see night-flight-director.ts) ────────────
    const rng: RandomSource = () => Math.random(); // production randomness; tests use a seeded source directly against the pure module
    let spawnQueue: QueuedSpawn[] = [];
    let spawnCursorX = 0;
    const recentHeightBands: HeightBand[] = [];
    const recentVerticalBands: VerticalBand[] = [];
    const recentTowerVariants: number[] = [];
    const recentEnemyAltBands: number[] = [];
    let lastRejectedReachability = 0;

    let skyline: Building[] = [];
    let skylineTileWidth = 0;
    let skylineScrollX = 0;

    let started = false; // first input received for the current run
    let everStarted = false; // true forever once the player has played at least once
    let running = false;
    let over = false;
    let distanceM = 0;
    let elapsedMs = 0;
    let speedProgress: SpeedProgressState = initialSpeedProgress();
    let toastUntil = 0;

    // ── Setup ──────────────────────────────────────────────────────────────

    function buildSkyline() {
      skyline = [];
      let x = 0;
      for (let i = 0; i < SKYLINE_BUILDING_COUNT; i++) {
        const w = (30 + Math.random() * 50) * scale;
        const h = (14 + Math.random() * 46) * scale;
        skyline.push({ x, width: w, height: h });
        x += w + (6 + Math.random() * 18) * scale;
      }
      skylineTileWidth = x;
    }

    function resize() {
      const size = fitCanvasToParent(canvas, ctx);
      const newWidth = size.width;
      const newHeight = size.height;

      width = newWidth;
      height = newHeight;
      scale = Math.min(1.4, Math.max(0.6, height / REFERENCE_HEIGHT));
      groundY = height - GROUND_MARGIN * scale;
      ceilingY = CEILING_MARGIN * scale;
      planeX = Math.min(width * 0.25, 190);
      isMobileWidth = width < MOBILE_WIDTH_BREAKPOINT;

      const bounds = headerContentBounds(width);
      contentLeft = bounds.left;
      contentRight = bounds.right;

      if (plane.y === 0) plane.y = height / 2;
      // Re-clamp instead of resetting — a resize/rotation mid-flight
      // shouldn't unfairly kill or rebuild an active run.
      const hullHalfH = (PLANE_DRAW_H * PLANE_HULL_H_FRAC * scale) / 2;
      plane.y = Math.min(Math.max(plane.y, ceilingY + hullHalfH), groundY - hullHalfH);

      if (spawnCursorX === 0) spawnCursorX = width + 200 * scale;
      buildSkyline();
    }

    // ── Obstacle director — spatial gap scheduling, difficulty tiers, mixed

    function currentDifficultyProfile(): DifficultyProfile {
      const base = difficultyProfileForDistance(distanceM);
      return isMobileWidth ? applyMobileAdjustments(base) : base;
    }

    function currentWorldSpeedPxPerS(): number {
      return BASE_WORLD_PX_PER_SECOND * scale * speedMultiplierForLevel(speedProgress.speedLevel);
    }

    function towerIntervalAt(tw: Tower): Interval {
      return { top: tw.y, bottom: tw.y + tw.height };
    }

    function generatePatternIntoQueue() {
      const profile = currentDifficultyProfile();
      const pattern = choosePattern(rng, profile);
      const baseSpeedPxPerS = BASE_WORLD_PX_PER_SECOND * scale;
      const worldSpeedPxPerS = currentWorldSpeedPxPerS();
      const playHeight = groundY - ceilingY;

      const climbRatePxS = sustainedClimbRatePxS(FLAP_VY_PX_S, GRAVITY_PX_S2, ASSUMED_FLAP_INTERVAL_S) * scale;
      const physics = {
        gravityPxS2: GRAVITY_PX_S2 * scale,
        climbRatePxS,
        maxFallVyPxS: MAX_FALL_VY_PX_S * scale,
        ceilingY,
        groundY,
      };
      const clearancePx = VERTICAL_SAFETY_CLEARANCE_PX * scale * (isMobileWidth ? MOBILE_CLEARANCE_MULTIPLIER : 1);
      const hullHalfH = (PLANE_DRAW_H * PLANE_HULL_H_FRAC * scale) / 2;
      const minCorridorPx = hullHalfH * 2 + clearancePx * 2;

      const items: QueuedSpawn[] = [];
      let checkY = plane.y;
      let checkVy = plane.vy;
      let checkDistancePx = 0;
      let nextItemDistancePx = Math.max(0, spawnCursorX - planeX);

      for (const slot of pattern.slots) {
        const deltaS = Math.max(0, (nextItemDistancePx - checkDistancePx) / worldSpeedPxPerS);
        let obstacleWidthPx = 0;
        let baseGapPx = 0;
        let closingSpeedPxPerS = 0;
        let item: QueuedSpawn | null = null;

        if (slot.kind === "tower") {
          for (let attempt = 0; attempt < 4 && !item; attempt++) {
            const { band: heightBand, frac } = slot.band
              ? { band: slot.band, frac: fracForBand(rng, profile, slot.band) }
              : pickHeightBand(rng, profile, recentHeightBands);
            const verticalBand: VerticalBand =
              attempt === 0 ? slot.verticalBand ?? pickVerticalBand(rng, profile, recentVerticalBands) : "bottom";
            const variant = pickTowerVariant(rng, TOWER_VARIANTS.length, recentTowerVariants) as 0 | 1 | 2;

            const cfg = TOWER_VARIANTS[variant];
            const desiredHeight = frac * playHeight * (attempt > 0 ? 0.65 : 1);
            const box = computeTowerBox(rng, verticalBand, desiredHeight, ceilingY, groundY, TOP_BAND_CLEARANCE_PX * scale);
            const towerWidth = box.height * cfg.aspect * (0.9 + rng() * 0.2);
            const blocked: Interval = { top: box.top, bottom: box.bottom };

            const check = validateReachability(checkY, checkVy, deltaS, physics, blocked, clearancePx, minCorridorPx);
            if (!check.ok) {
              lastRejectedReachability++;
              continue;
            }

            recentHeightBands.push(heightBand);
            if (recentHeightBands.length > 8) recentHeightBands.shift();
            recentVerticalBands.push(verticalBand);
            if (recentVerticalBands.length > 8) recentVerticalBands.shift();
            recentTowerVariants.push(variant);
            if (recentTowerVariants.length > 8) recentTowerVariants.shift();

            const chosen = chooseNearestInterval(check.freeIntervals, checkY);
            checkY = Math.min(Math.max(checkY, chosen.top), chosen.bottom);
            checkVy = 0;
            checkDistancePx = nextItemDistancePx;

            obstacleWidthPx = towerWidth;
            baseGapPx = BASE_GAP_TOWER_PX * scale;
            closingSpeedPxPerS = worldSpeedPxPerS;
            item = { kind: "tower", top: box.top, height: box.height, width: towerWidth, variant, gapAfter: 0 };
          }
        } else if (profile.enemyAltitudeBands.length > 0) {
          for (let attempt = 0; attempt < 4 && !item; attempt++) {
            const altBandIndex = pickEnemyAltitudeBandIndex(rng, profile, recentEnemyAltBands);
            if (altBandIndex < 0) break;
            const band = profile.enemyAltitudeBands[altBandIndex];
            const offsetFrac = 0.3 + rng() * 0.4;
            const candidateY = ceilingY + playHeight * (band.minFrac + offsetFrac * (band.maxFrac - band.minFrac));
            const hitHalfH = (ENEMY_DRAW_H * ENEMY_HULL_H_FRAC * scale) / 2;
            const relSpeedPxS = pickEnemyRelativeSpeed(rng, profile) * scale;
            const blocked: Interval = {
              top: candidateY - hitHalfH - ENEMY_SAFETY_MARGIN_PX * scale,
              bottom: candidateY + hitHalfH + ENEMY_SAFETY_MARGIN_PX * scale,
            };

            const check = validateReachability(checkY, checkVy, deltaS, physics, blocked, clearancePx, minCorridorPx);
            if (!check.ok) {
              lastRejectedReachability++;
              continue;
            }

            recentEnemyAltBands.push(altBandIndex);
            if (recentEnemyAltBands.length > 8) recentEnemyAltBands.shift();

            const chosen = chooseNearestInterval(check.freeIntervals, checkY);
            checkY = Math.min(Math.max(checkY, chosen.top), chosen.bottom);
            checkVy = 0;
            checkDistancePx = nextItemDistancePx;

            obstacleWidthPx = ENEMY_DRAW_W * scale;
            baseGapPx = BASE_GAP_ENEMY_PX * scale;
            closingSpeedPxPerS = worldSpeedPxPerS + relSpeedPxS;
            item = { kind: "enemy", altBandIndex, relSpeedPxS, gapAfter: 0 };
          }
        }

        if (!item) continue; // no valid placement found — skip this slot rather than force an unfair obstacle

        const minGap = computeMinGapPx(obstacleWidthPx, worldSpeedPxPerS, baseSpeedPxPerS, baseGapPx, profile.gapCoefficient);
        let gap = randomizeGap(rng, minGap, profile.maxGapCoefficient);
        for (let attempt = 0; attempt < 5 && !reactionTimeOk(gap, closingSpeedPxPerS, profile.reactionTimeFloorS); attempt++) {
          gap = randomizeGap(rng, minGap, profile.maxGapCoefficient * 1.3);
        }
        if (!reactionTimeOk(gap, closingSpeedPxPerS, profile.reactionTimeFloorS)) {
          gap = profile.reactionTimeFloorS * closingSpeedPxPerS * 1.05;
        }

        item.gapAfter = gap;
        items.push(item);
        nextItemDistancePx += gap;
      }

      spawnQueue.push(...items);
    }

    function executeEnemySpawn(item: Extract<QueuedSpawn, { kind: "enemy" }>) {
      const profile = currentDifficultyProfile();
      const maxEnemies = Math.min(ENEMY_MAX_COUNT, profile.maxActiveEnemies);
      if (enemies.length >= maxEnemies) return;
      const band = profile.enemyAltitudeBands[item.altBandIndex];
      if (!band) return;
      const playHeight = groundY - ceilingY;

      const drawH = ENEMY_DRAW_H * scale;
      const drawW = ENEMY_DRAW_W * scale;
      const hitHalfH = (drawH * ENEMY_HULL_H_FRAC) / 2;
      const hitHalfW = (drawW * ENEMY_HULL_W_FRAC) / 2;
      const towerIntervals = towers.map(towerIntervalAt);

      for (const offsetFrac of ENEMY_ALTITUDE_RETRY_OFFSETS) {
        const frac = band.minFrac + offsetFrac * (band.maxFrac - band.minFrac);
        const candidateY = ceilingY + playHeight * frac;
        if (altitudeIsSafeAgainstIntervals(candidateY, hitHalfH, towerIntervals, ENEMY_SAFETY_MARGIN_PX * scale)) {
          enemies.push({ x: width + drawW, y: candidateY, hitHalfW, hitHalfH, drawW, drawH, relSpeedPxS: item.relSpeedPxS });
          return;
        }
      }
      // No safe altitude in this band right now — skip rather than force an unfair spawn.
    }

    function executeSpawnItem(item: QueuedSpawn) {
      if (item.kind === "tower") {
        const profile = currentDifficultyProfile();
        if (towers.length >= profile.maxActiveTowers) return; // challenge-density budget — drop silently, never adds clutter

        const cfg = TOWER_VARIANTS[item.variant];
        const antennaHeight = item.height * cfg.antennaHeightFrac;
        const antennaWidth = item.width * cfg.antennaWidthFrac;
        const antennaOffsetX = (item.width - antennaWidth) / 2;
        const crownHeight = item.height * cfg.crownHeightFrac;
        const crownWidth = item.width * cfg.crownWidthFrac;
        const crownOffsetX = (item.width - crownWidth) / 2;
        const playHeight = groundY - ceilingY;

        towers.push({
          x: spawnCursorX,
          y: item.top,
          width: item.width,
          height: item.height,
          variant: item.variant,
          crownHeight,
          crownWidth,
          crownOffsetX,
          antennaHeight,
          antennaWidth,
          antennaOffsetX,
          midLight: item.height > playHeight * 0.35,
          lightPhase: rng() * Math.PI * 2,
          floating: item.top + item.height < groundY - 0.5,
        });
      } else {
        executeEnemySpawn(item);
      }
    }

    function advanceSpawnQueue() {
      let iterations = 0;
      while (spawnCursorX <= width && iterations < 10) {
        iterations++;
        if (spawnQueue.length === 0) {
          generatePatternIntoQueue();
          if (spawnQueue.length === 0) break;
        }
        const item = spawnQueue.shift()!;
        executeSpawnItem(item);
        spawnCursorX += item.gapAfter;
      }
    }

    // ── Collision — must match rendered geometry exactly (see docs/frontend/design-system/night-flight.md) ──

    function planeHalfExtents(): { hw: number; hh: number } {
      return {
        hw: (PLANE_DRAW_W * PLANE_HULL_W_FRAC * scale) / 2,
        hh: (PLANE_DRAW_H * PLANE_HULL_H_FRAC * scale) / 2,
      };
    }

    function collidesTowersAndGround(): boolean {
      const { hw, hh } = planeHalfExtents();
      const planeLeft = planeX - hw;
      const planeRight = planeX + hw;
      const planeTop = plane.y - hh;
      const planeBottom = plane.y + hh;
      // Ceiling is a soft correction (handled in update()), never lethal.
      // Ground is a real rendered surface (see drawGround) — hitting it is a real crash.
      if (planeBottom >= groundY) return true;

      for (const tw of towers) {
        // Broad-phase against the widest part (the base) — crown/antenna are
        // always centered and narrower, so if the base doesn't overlap, nothing does.
        if (planeRight < tw.x || planeLeft > tw.x + tw.width) continue;

        const spriteTopY = tw.y;
        const antennaBottomY = spriteTopY + tw.antennaHeight;
        const crownBottomY = antennaBottomY + tw.crownHeight; // == base's top edge
        const spriteBottomY = tw.y + tw.height; // the tower's actual bottom — not always the ground anymore

        if (planeBottom > crownBottomY && planeTop < spriteBottomY) return true; // inside the full-width base
        if (planeBottom > antennaBottomY && planeTop < crownBottomY) {
          const left = tw.x + tw.crownOffsetX;
          const right = left + tw.crownWidth;
          if (planeRight >= left && planeLeft <= right) return true;
        } else if (planeBottom > spriteTopY && planeTop < antennaBottomY) {
          const left = tw.x + tw.antennaOffsetX;
          const right = left + tw.antennaWidth;
          if (planeRight >= left && planeLeft <= right) return true;
        }
      }
      return false;
    }

    function collidesEnemy(): boolean {
      const { hw, hh } = planeHalfExtents();
      for (const en of enemies) {
        if (Math.abs(planeX - en.x) > hw + en.hitHalfW) continue;
        if (Math.abs(plane.y - en.y) > hh + en.hitHalfH) continue;
        return true;
      }
      return false;
    }

    // ── Game flow ──────────────────────────────────────────────────────────

    function endRun() {
      running = false;
      over = true;
      const finalDistance = Number.isFinite(distanceM) && distanceM >= 0 ? Math.floor(distanceM) : 0;
      const finalTime = Number.isFinite(elapsedMs) && elapsedMs >= 0 ? Math.round(elapsedMs) : 0;
      const distanceRecord = maybeSaveDistance(finalDistance);
      const timeRecord = maybeSaveTime(finalTime);
      const records = readRecords();
      setGameOver(true);
      setLastResult({
        distanceM: finalDistance,
        timeMs: finalTime,
        bestDistanceM: records.bestDistanceM,
        bestTimeMs: records.bestTimeMs,
        distanceRecord,
        timeRecord,
      });
    }

    function resetRun() {
      plane.y = height / 2;
      plane.vy = 0;
      plane.rotation = 0;
      towers = [];
      enemies = [];
      trail = [];
      trailSampleAcc = 0;
      spawnQueue = [];
      spawnCursorX = width + 200 * scale;
      recentHeightBands.length = 0;
      recentVerticalBands.length = 0;
      recentTowerVariants.length = 0;
      recentEnemyAltBands.length = 0;
      lastRejectedReachability = 0;
      distanceM = 0;
      elapsedMs = 0;
      speedProgress = initialSpeedProgress();
      toastUntil = 0;
      started = false;
      running = false;
      over = false;
      setGameOver(false);
      setLastResult(null);
    }
    resetRef.current = resetRun;

    function handleFlapOrStart() {
      if (frozenRef.current) return;
      if (over) {
        resetRun();
        return;
      }
      if (!started) {
        started = true;
        everStarted = true;
        running = true;
        plane.vy = FLAP_VY_PX_S * scale;
        onStartRef.current?.();
        return;
      }
      if (running) {
        plane.vy = FLAP_VY_PX_S * scale;
      }
    }

    // ── Update ─────────────────────────────────────────────────────────────

    function update(dt: number, now: number) {
      if (!running) return;

      plane.vy = Math.min(plane.vy + GRAVITY_PX_S2 * scale * dt, MAX_FALL_VY_PX_S * scale);
      plane.y += plane.vy * dt;
      plane.rotation = Math.max(-0.5, Math.min(0.7, plane.vy / (MAX_FALL_VY_PX_S * scale)));

      // Ceiling: gentle clamp, not a death — the top of the sky is open space, not an obstacle.
      const hullHalfH = (PLANE_DRAW_H * PLANE_HULL_H_FRAC * scale) / 2;
      if (plane.y - hullHalfH < ceilingY) {
        plane.y = ceilingY + hullHalfH;
        if (plane.vy < 0) plane.vy = 0;
      }

      elapsedMs += dt * 1000;

      // ── Speed progression — one-shot milestone state machine, additive
      const speedMultiplier = speedMultiplierForLevel(speedProgress.speedLevel);
      distanceM += BASE_METERS_PER_SECOND * speedMultiplier * dt;
      if (!Number.isFinite(distanceM) || distanceM < 0) distanceM = 0; // defensive — should be unreachable after the fix above

      const { state: newSpeedProgress, leveledUp } = advanceSpeedProgress(distanceM, speedProgress);
      speedProgress = newSpeedProgress;
      if (leveledUp) toastUntil = now + TOAST_DURATION_MS;

      const worldSpeed = currentWorldSpeedPxPerS();
      for (const tw of towers) tw.x -= worldSpeed * dt;
      towers = towers.filter((tw) => tw.x + tw.width > -50);

      spawnCursorX -= worldSpeed * dt;
      advanceSpawnQueue();

      for (const en of enemies) en.x -= (worldSpeed + en.relSpeedPxS) * dt;
      enemies = enemies.filter((en) => en.x + en.drawW > -50);

      skylineScrollX -= worldSpeed * SKYLINE_PARALLAX * dt;
      if (skylineTileWidth > 0 && skylineScrollX <= -skylineTileWidth) skylineScrollX += skylineTileWidth;

      trailSampleAcc += dt * 1000;
      while (trailSampleAcc >= TRAIL_SAMPLE_MS) {
        trailSampleAcc -= TRAIL_SAMPLE_MS;
        trail.push({ x: planeX, y: plane.y });
        if (trail.length > TRAIL_LENGTH) trail.shift();
      }

      if (debugCollision) {
        (window as unknown as { __nightFlightDebug?: NightFlightDebugSnapshot }).__nightFlightDebug = {
          distanceM,
          speedLevel: speedProgress.speedLevel,
          speedMultiplier,
          worldSpeedPxS: worldSpeed,
          towerCount: towers.length,
          enemyCount: enemies.length,
          spawnQueueLength: spawnQueue.length,
          elapsedMs,
          running,
          lastRejectedReachability,
        };
      }

      if (collidesTowersAndGround() || collidesEnemy()) endRun();
    }

    // ── Draw — ground/horizon ────────────────────────────────────────────

    function drawGround() {
      ctx.fillStyle = "#020203";
      ctx.fillRect(0, groundY, width, height - groundY);
      ctx.strokeStyle = "rgba(255,255,255,0.06)";
      ctx.beginPath();
      ctx.moveTo(0, groundY + 0.5);
      ctx.lineTo(width, groundY + 0.5);
      ctx.stroke();
    }

    function drawSkyline() {
      if (skylineTileWidth <= 0) return;
      ctx.fillStyle = "rgba(255,255,255,0.035)";
      let base = skylineScrollX % skylineTileWidth;
      if (base > 0) base -= skylineTileWidth;
      for (let offset = base; offset < width + skylineTileWidth; offset += skylineTileWidth) {
        for (const b of skyline) {
          const bx = offset + b.x;
          if (bx + b.width < 0 || bx > width) continue;
          ctx.fillRect(bx, groundY - b.height, b.width, b.height);
        }
      }
    }

    // ── Draw — towers ──────────────────────────────────────────────────────

    function drawLight(x: number, y: number, phase: number, now: number) {
      const pulse = reduceMotion ? 0.8 : 0.5 + Math.sin(now * 0.0025 + phase) * 0.4;
      ctx.save();
      ctx.shadowColor = "rgba(220,38,38,0.8)";
      ctx.shadowBlur = 5;
      ctx.beginPath();
      ctx.arc(x, y, 1.8 * scale, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(220,38,38,${pulse})`;
      ctx.fill();
      ctx.restore();
    }

    function drawTower(tw: Tower, now: number) {
      const cfg = TOWER_VARIANTS[tw.variant];
      const spriteTopY = tw.y;
      const img = images[cfg.src];

      if (spriteReady(img)) {
        ctx.drawImage(
          img,
          cfg.srcRect.sx,
          cfg.srcRect.sy,
          cfg.srcRect.sw,
          cfg.srcRect.sh,
          tw.x,
          spriteTopY,
          tw.width,
          tw.height,
        );
      } else {
        ctx.fillStyle = "#111116";
        ctx.fillRect(tw.x, spriteTopY, tw.width, tw.height);
      }

      if (tw.floating) {
        const spriteBottomY = tw.y + tw.height;
        const glowHalf = 6 * scale;
        const grad = ctx.createLinearGradient(0, spriteBottomY - glowHalf, 0, spriteBottomY + glowHalf);
        grad.addColorStop(0, "rgba(220,38,38,0)");
        grad.addColorStop(0.5, "rgba(220,38,38,0.08)");
        grad.addColorStop(1, "rgba(220,38,38,0)");
        ctx.fillStyle = grad;
        ctx.fillRect(tw.x, spriteBottomY - glowHalf, tw.width, glowHalf * 2);
      }

      const antennaBottomY = spriteTopY + tw.antennaHeight;
      drawLight(tw.x + tw.antennaOffsetX + tw.antennaWidth / 2, spriteTopY + tw.antennaHeight * 0.3, tw.lightPhase, now);
      if (tw.midLight) {
        drawLight(tw.x + tw.width / 2, antennaBottomY + tw.crownHeight + (tw.height - tw.crownHeight - tw.antennaHeight) * 0.35, tw.lightPhase + 1.7, now);
      }
    }

    // ── Draw — aircraft ──────────────────────────────────────────────────

    function drawTrail() {
      if (reduceMotion || trail.length < 2) return;
      ctx.save();
      ctx.lineCap = "round";
      for (let i = 1; i < trail.length; i++) {
        const t = i / trail.length;
        const a = trail[i - 1];
        const b = trail[i];
        // Short and quickly fading — an exhaust wisp, not a rocket contrail.
        ctx.strokeStyle = `rgba(220,38,38,${0.22 * t})`;
        ctx.lineWidth = Math.max(0.5, 1.1 * t);
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
      ctx.restore();
    }

    function drawPlane() {
      const drawW = PLANE_DRAW_W * scale;
      const drawH = PLANE_DRAW_H * scale;
      const img = images[PLAYER_SPRITE.src];

      ctx.save();
      ctx.translate(planeX, plane.y);
      ctx.rotate(plane.rotation);

      if (spriteReady(img)) {
        const r = PLAYER_SPRITE.srcRect;
        ctx.drawImage(img, r.sx, r.sy, r.sw, r.sh, -drawW / 2, -drawH / 2, drawW, drawH);
      } else {
        ctx.fillStyle = "#f0f0f2";
        ctx.beginPath();
        ctx.ellipse(0, 0, drawW / 2, drawH / 2, 0, 0, Math.PI * 2);
        ctx.fill();
      }

      // Subtle engine accent at the tail — a dot, not a flame plume.
      ctx.save();
      ctx.shadowColor = "rgba(220,38,38,0.8)";
      ctx.shadowBlur = running && !reduceMotion ? 4 : 1.5;
      ctx.fillStyle = "rgba(220,38,38,0.85)";
      ctx.beginPath();
      ctx.ellipse(-drawW * 0.46, 0, drawW * 0.03, drawW * 0.03, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      ctx.restore();
    }

    function drawEnemy(en: Enemy, now: number) {
      const img = images[ENEMY_SPRITE.src];
      ctx.save();
      ctx.translate(en.x, en.y);
      ctx.rotate(ENEMY_ROTATION_RAD);

      if (spriteReady(img)) {
        const r = ENEMY_SPRITE.srcRect;
        ctx.drawImage(img, r.sx, r.sy, r.sw, r.sh, -en.drawW / 2, -en.drawH / 2, en.drawW, en.drawH);
      } else {
        ctx.fillStyle = "#9a9aa2";
        ctx.beginPath();
        ctx.ellipse(0, 0, en.drawW / 2, en.drawH / 2, 0, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // Restrained nav light — static, low-opacity, not a beacon.
      ctx.save();
      ctx.shadowColor = "rgba(220,38,38,0.7)";
      ctx.shadowBlur = 3;
      ctx.fillStyle = "rgba(220,38,38,0.55)";
      ctx.beginPath();
      ctx.arc(en.x, en.y, 1.4 * scale, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
      void now;
    }

    // ── Draw — HUD ─────────────────────────────────────────────────────────

    function drawHud(now: number) {
      const topPad = 16 * scale;
      ctx.textBaseline = "alphabetic";
      ctx.font = siteCanvasFont(11 * scale);

      const records = readRecords();

      if (everStarted) {
        ctx.fillStyle = "rgba(255,255,255,0.75)";
        ctx.textAlign = "left";
        ctx.fillText(`${t.distance_label} // ${formatDistance(distanceM)} M`, contentLeft, topPad + 12 * scale);
        ctx.fillText(`${t.time_label} // ${formatTime(elapsedMs)}`, contentLeft, topPad + 30 * scale);
      }

      ctx.fillStyle = "rgba(255,255,255,0.4)";
      ctx.textAlign = "right";
      ctx.fillText(`${t.best_distance_label} // ${formatDistance(records.bestDistanceM)} M`, contentRight, topPad + 12 * scale);
      ctx.fillText(`${t.best_time_label} // ${formatTime(records.bestTimeMs)}`, contentRight, topPad + 30 * scale);

      if (now < toastUntil) {
        const life = 1 - (toastUntil - now) / TOAST_DURATION_MS;
        const alpha = life < 0.2 ? life / 0.2 : life > 0.7 ? (1 - life) / 0.3 : 1;
        ctx.fillStyle = `rgba(220,38,38,${Math.max(0, Math.min(0.85, alpha))})`;
        ctx.textAlign = "center";
        ctx.font = siteCanvasFont(11 * scale);
        ctx.fillText(t.speed_up, width / 2, topPad + 12 * scale);
      }
    }

    function drawDebugCollision() {
      ctx.save();
      ctx.lineWidth = 1;
      ctx.strokeStyle = "#39ff14";
      const { hw, hh } = planeHalfExtents();
      ctx.strokeRect(planeX - hw, plane.y - hh, hw * 2, hh * 2);

      for (const tw of towers) {
        const spriteTopY = tw.y;
        const antennaBottomY = spriteTopY + tw.antennaHeight;
        const crownBottomY = antennaBottomY + tw.crownHeight;
        const spriteBottomY = tw.y + tw.height;
        ctx.strokeRect(tw.x, crownBottomY, tw.width, spriteBottomY - crownBottomY);
        ctx.strokeRect(tw.x + tw.crownOffsetX, antennaBottomY, tw.crownWidth, tw.crownHeight);
        ctx.strokeRect(tw.x + tw.antennaOffsetX, spriteTopY, tw.antennaWidth, tw.antennaHeight);
      }

      ctx.strokeStyle = "#ffaa00";
      for (const en of enemies) {
        ctx.strokeRect(en.x - en.hitHalfW, en.y - en.hitHalfH, en.hitHalfW * 2, en.hitHalfH * 2);
      }

      // Current tier's enemy altitude bands (not a single fixed corridor —
      // see night-flight-director.ts DifficultyProfile.enemyAltitudeBands).
      const playHeight = groundY - ceilingY;
      const profile = currentDifficultyProfile();
      ctx.strokeStyle = "rgba(255,170,0,0.35)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      for (const band of profile.enemyAltitudeBands) {
        ctx.moveTo(0, ceilingY + playHeight * band.minFrac);
        ctx.lineTo(width, ceilingY + playHeight * band.minFrac);
        ctx.moveTo(0, ceilingY + playHeight * band.maxFrac);
        ctx.lineTo(width, ceilingY + playHeight * band.maxFrac);
      }
      ctx.stroke();
      ctx.setLineDash([]);

      // Live reachable vertical envelope for a representative short
      // look-ahead window, drawn as a translucent band ahead of the plane.
      const climbRatePxS = sustainedClimbRatePxS(FLAP_VY_PX_S, GRAVITY_PX_S2, ASSUMED_FLAP_INTERVAL_S) * scale;
      const lookaheadS = 0.6;
      const envMinY = reachableMinY(plane.y, lookaheadS, climbRatePxS, ceilingY);
      const envMaxY = reachableMaxY(plane.y, plane.vy, lookaheadS, GRAVITY_PX_S2 * scale, MAX_FALL_VY_PX_S * scale, groundY);
      const markerX = Math.min(width - 20 * scale, planeX + 220 * scale);
      ctx.fillStyle = "rgba(56,189,248,0.15)";
      ctx.fillRect(markerX - 10 * scale, envMinY, 20 * scale, Math.max(0, envMaxY - envMinY));
      ctx.strokeStyle = "rgba(56,189,248,0.6)";
      ctx.strokeRect(markerX - 10 * scale, envMinY, 20 * scale, Math.max(0, envMaxY - envMinY));

      ctx.strokeStyle = "#ff00ff";
      ctx.beginPath();
      ctx.moveTo(0, ceilingY);
      ctx.lineTo(width, ceilingY);
      ctx.moveTo(0, groundY);
      ctx.lineTo(width, groundY);
      ctx.stroke();

      ctx.fillStyle = "rgba(255,255,255,0.7)";
      ctx.textAlign = "left";
      ctx.font = `${10 * scale}px monospace`;
      ctx.fillText(`rejected: ${lastRejectedReachability}`, 8 * scale, height - 8 * scale);
      ctx.restore();
    }

    function draw(now: number) {
      ctx.clearRect(0, 0, width, height);
      drawGround();
      drawSkyline();
      for (const tw of towers) drawTower(tw, now);
      for (const en of enemies) drawEnemy(en, now);
      drawTrail();
      drawPlane();
      drawHud(now);
      if (debugCollision) drawDebugCollision();
    }

    // ── Animation loop ─────────────────────────────────────────────────────

    function tick(ts: number) {
      if (suspended || frozenRef.current) {
        rafId = requestAnimationFrame(tick);
        return;
      }
      const dt = clampDelta(lastTs ? (ts - lastTs) / 1000 : 0, MAX_DT);
      lastTs = ts;
      update(dt, ts);
      draw(ts);
      rafId = requestAnimationFrame(tick);
    }

    // ── Input ──────────────────────────────────────────────────────────────

    function isInteractiveTarget(el: EventTarget | null): boolean {
      if (!(el instanceof HTMLElement)) return false;
      return ["BUTTON", "INPUT", "TEXTAREA", "SELECT", "A"].includes(el.tagName) || el.isContentEditable;
    }

    function onKeyDown(e: KeyboardEvent) {
      if (e.code !== "Space") return;
      if (isInteractiveTarget(document.activeElement)) return;
      e.preventDefault();
      handleFlapOrStart();
    }

    function onPointerDown(e: PointerEvent) {
      e.preventDefault();
      handleFlapOrStart();
    }

    // ── Wire up ──────────────────────────────────────────────────────────

    let resizeTimeout: ReturnType<typeof setTimeout>;
    function onResize() {
      clearTimeout(resizeTimeout);
      resizeTimeout = setTimeout(resize, 200);
    }

    function onVisibilityChange() {
      suspended = document.hidden;
      if (!suspended) lastTs = performance.now();
    }

    resize();
    draw(performance.now());
    window.addEventListener("resize", onResize);
    window.addEventListener("keydown", onKeyDown);
    canvas.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("visibilitychange", onVisibilityChange);
    rafId = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafId);
      clearTimeout(resizeTimeout);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("keydown", onKeyDown);
      canvas.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  const handleFlyAgain = useCallback(() => resetRef.current(), []);

  return (
    <>
      <canvas ref={canvasRef} aria-hidden className="absolute inset-0 touch-none" />

      {gameOver && lastResult && (
        <div className="absolute inset-0 z-20 flex items-center justify-center px-6 pointer-events-none">
          <div className="pointer-events-auto text-center bg-background/85 backdrop-blur-md border border-border rounded-xl px-8 py-6 max-w-xs">
            <p className="text-xs font-medium uppercase tracking-[0.3em] text-accent-bright/70 mb-4">
              {t.game_over_left} // {t.game_over_right}
            </p>
            <div className="text-sm text-foreground space-y-1 mb-2">
              <p>{t.distance_label} // {formatDistance(lastResult.distanceM)} M{lastResult.distanceRecord ? " ★" : ""}</p>
              <p>{t.time_label} // {formatTime(lastResult.timeMs)}{lastResult.timeRecord ? " ★" : ""}</p>
            </div>
            <div className="text-xs text-muted-foreground space-y-1 mb-6">
              <p>{t.best_distance_label} // {formatDistance(lastResult.bestDistanceM)} M</p>
              <p>{t.best_time_label} // {formatTime(lastResult.bestTimeMs)}</p>
            </div>
            <button onClick={handleFlyAgain} className={buttonVariants({ variant: "secondary", size: "md" })}>
              {t.retry_button}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
