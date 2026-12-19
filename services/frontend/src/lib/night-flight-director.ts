
// ── Seedable RNG ─────────────────────────────────────────────────────────

export type RandomSource = () => number;

export function mulberry32(seed: number): RandomSource {
  let a = seed >>> 0;
  return function rng() {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function systemRandom(): number {
  return Math.random();
}

// ── Numeric safety ───────────────────────────────────────────────────────

export function safeFinite(n: number, fallback: number): number {
  return Number.isFinite(n) ? n : fallback;
}

export function clampDelta(rawDtSeconds: number, maxDtSeconds: number): number {
  if (!Number.isFinite(rawDtSeconds) || rawDtSeconds < 0) return 0;
  return Math.min(rawDtSeconds, maxDtSeconds);
}

export const MAX_SAFE_RECORD_VALUE = Number.MAX_SAFE_INTEGER;

export function sanitizeRecordValue(raw: unknown): number | null {
  const n = typeof raw === "number" ? raw : Number(raw);
  if (!Number.isFinite(n)) return null;
  if (n < 0) return null;
  if (n > MAX_SAFE_RECORD_VALUE) return null;
  return Math.round(n);
}

// ── Speed milestone state machine ────────────────────────────────────────

export function milestoneIntervalFor(milestone: number): number {
  if (milestone < 1000) return 100;
  if (milestone < 10000) return 1000;
  return 10000;
}

export function nextMilestoneFrom(milestone: number): number {
  return milestone + milestoneIntervalFor(milestone);
}

export interface SpeedProgressState {
  speedLevel: number;
  nextMilestone: number;
}

export function initialSpeedProgress(): SpeedProgressState {
  return { speedLevel: 0, nextMilestone: milestoneIntervalFor(0) };
}

const MAX_MILESTONE_ITERATIONS = 1000;

export function advanceSpeedProgress(
  distanceM: number,
  state: SpeedProgressState,
): { state: SpeedProgressState; leveledUp: boolean; levelsGained: number } {
  if (!Number.isFinite(distanceM)) return { state, leveledUp: false, levelsGained: 0 };

  let speedLevel = state.speedLevel;
  let nextMilestone = state.nextMilestone;
  let levelsGained = 0;

  while (distanceM >= nextMilestone && levelsGained < MAX_MILESTONE_ITERATIONS) {
    speedLevel += 1;
    nextMilestone = nextMilestoneFrom(nextMilestone);
    levelsGained += 1;
  }

  if (levelsGained === 0) return { state, leveledUp: false, levelsGained: 0 };
  return { state: { speedLevel, nextMilestone }, leveledUp: true, levelsGained };
}

export const SPEED_LEVEL_STEP = 0.1;
export const MAX_SPEED_MULTIPLIER = 3.0;

export function speedMultiplierForLevel(speedLevel: number, maxMultiplier = MAX_SPEED_MULTIPLIER): number {
  const level = Number.isFinite(speedLevel) && speedLevel > 0 ? speedLevel : 0;
  return Math.min(1 + level * SPEED_LEVEL_STEP, maxMultiplier);
}

// ── Difficulty tiers ──────────────────────────────────────────────────────

export type DifficultyTier = 0 | 1 | 2 | 3 | 4;

export const TIER_BOUNDARIES_M: readonly number[] = [0, 250, 1000, 3000, 10000];

export function tierForDistance(distanceM: number): DifficultyTier {
  const d = Number.isFinite(distanceM) ? distanceM : 0;
  if (d < TIER_BOUNDARIES_M[1]) return 0;
  if (d < TIER_BOUNDARIES_M[2]) return 1;
  if (d < TIER_BOUNDARIES_M[3]) return 2;
  if (d < TIER_BOUNDARIES_M[4]) return 3;
  return 4;
}

export type PatternType =
  | "TOWER_SOLO"
  | "TOWER_TOWER"
  | "TOWER_ENEMY"
  | "ENEMY_TOWER"
  | "TALL_LOW"
  | "LOW_ENEMY_MEDIUM"
  | "ALTERNATING_CORRIDOR"
  | "CENTER_CHOICE"
  | "PROGRESSIVE_CLIMB"
  | "PROGRESSIVE_DESCENT"
  | "AIR_TRAFFIC_TRANSITION"
  | "SPLIT_DECISION";

export interface AltitudeBand {
  minFrac: number;
  maxFrac: number;
}

export type VerticalBand = "bottom" | "lower_middle" | "center" | "upper_middle" | "top";

export const VERTICAL_BANDS: readonly VerticalBand[] = ["bottom", "lower_middle", "center", "upper_middle", "top"];

export const VERTICAL_BAND_CENTER_FRAC: Readonly<Record<VerticalBand, { min: number; max: number }>> = {
  bottom: { min: 0.82, max: 0.96 },
  lower_middle: { min: 0.62, max: 0.78 },
  center: { min: 0.42, max: 0.58 },
  upper_middle: { min: 0.22, max: 0.38 },
  top: { min: 0.06, max: 0.2 },
};

export interface DifficultyProfile {
  tier: DifficultyTier;
  towerHeightMinFrac: number;
  towerHeightMaxFrac: number;
  towerTallChance: number;
  towerTallMinFrac: number;
  towerTallMaxFrac: number;
  verticalBandWeights: Readonly<Record<VerticalBand, number>>;
  enemyEnabled: boolean;
  enemyRelativeSpeedMinPxS: number;
  enemyRelativeSpeedMaxPxS: number;
  enemyAltitudeBands: readonly AltitudeBand[];
  gapCoefficient: number;
  maxGapCoefficient: number;
  reactionTimeFloorS: number;
  maxActiveTowers: number;
  maxActiveEnemies: number;
  patternWeights: Readonly<Record<PatternType, number>>;
}

const TIER_PROFILES: Readonly<Record<DifficultyTier, DifficultyProfile>> = {
  0: {
    tier: 0,
    towerHeightMinFrac: 0.22,
    towerHeightMaxFrac: 0.34,
    towerTallChance: 0,
    towerTallMinFrac: 0.34,
    towerTallMaxFrac: 0.34,
    verticalBandWeights: { bottom: 65, lower_middle: 35, center: 0, upper_middle: 0, top: 0 },
    enemyEnabled: false,
    enemyRelativeSpeedMinPxS: 0,
    enemyRelativeSpeedMaxPxS: 0,
    enemyAltitudeBands: [],
    gapCoefficient: 1.5,
    maxGapCoefficient: 2.0,
    reactionTimeFloorS: 1.1,
    maxActiveTowers: 2,
    maxActiveEnemies: 0,
    patternWeights: {
      TOWER_SOLO: 70,
      TOWER_TOWER: 30,
      TOWER_ENEMY: 0,
      ENEMY_TOWER: 0,
      TALL_LOW: 0,
      LOW_ENEMY_MEDIUM: 0,
      ALTERNATING_CORRIDOR: 0,
      CENTER_CHOICE: 0,
      PROGRESSIVE_CLIMB: 0,
      PROGRESSIVE_DESCENT: 0,
      AIR_TRAFFIC_TRANSITION: 0,
      SPLIT_DECISION: 0,
    },
  },
  1: {
    tier: 1,
    towerHeightMinFrac: 0.25,
    towerHeightMaxFrac: 0.38,
    towerTallChance: 0.12,
    towerTallMinFrac: 0.38,
    towerTallMaxFrac: 0.44,
    verticalBandWeights: { bottom: 40, lower_middle: 35, center: 20, upper_middle: 5, top: 0 },
    enemyEnabled: true,
    enemyRelativeSpeedMinPxS: 100,
    enemyRelativeSpeedMaxPxS: 120,
    enemyAltitudeBands: [{ minFrac: 0.15, maxFrac: 0.25 }],
    gapCoefficient: 1.3,
    maxGapCoefficient: 1.9,
    reactionTimeFloorS: 1.0,
    maxActiveTowers: 2,
    maxActiveEnemies: 1,
    patternWeights: {
      TOWER_SOLO: 50,
      TOWER_TOWER: 25,
      TOWER_ENEMY: 8,
      ENEMY_TOWER: 7,
      TALL_LOW: 0,
      LOW_ENEMY_MEDIUM: 0,
      ALTERNATING_CORRIDOR: 5,
      CENTER_CHOICE: 5,
      PROGRESSIVE_CLIMB: 0,
      PROGRESSIVE_DESCENT: 0,
      AIR_TRAFFIC_TRANSITION: 0,
      SPLIT_DECISION: 0,
    },
  },
  2: {
    tier: 2,
    towerHeightMinFrac: 0.25,
    towerHeightMaxFrac: 0.42,
    towerTallChance: 0.15,
    towerTallMinFrac: 0.42,
    towerTallMaxFrac: 0.48,
    verticalBandWeights: { bottom: 25, lower_middle: 25, center: 25, upper_middle: 20, top: 5 },
    enemyEnabled: true,
    enemyRelativeSpeedMinPxS: 90,
    enemyRelativeSpeedMaxPxS: 130,
    enemyAltitudeBands: [
      { minFrac: 0.12, maxFrac: 0.22 },
      { minFrac: 0.25, maxFrac: 0.35 },
    ],
    gapCoefficient: 1.1,
    maxGapCoefficient: 1.85,
    reactionTimeFloorS: 0.9,
    maxActiveTowers: 3,
    maxActiveEnemies: 1,
    patternWeights: {
      TOWER_SOLO: 25,
      TOWER_TOWER: 20,
      TOWER_ENEMY: 12,
      ENEMY_TOWER: 12,
      TALL_LOW: 8,
      LOW_ENEMY_MEDIUM: 0,
      ALTERNATING_CORRIDOR: 8,
      CENTER_CHOICE: 8,
      PROGRESSIVE_CLIMB: 4,
      PROGRESSIVE_DESCENT: 4,
      AIR_TRAFFIC_TRANSITION: 4,
      SPLIT_DECISION: 0,
    },
  },
  3: {
    tier: 3,
    towerHeightMinFrac: 0.28,
    towerHeightMaxFrac: 0.44,
    towerTallChance: 0.18,
    towerTallMinFrac: 0.44,
    towerTallMaxFrac: 0.49,
    verticalBandWeights: { bottom: 20, lower_middle: 20, center: 20, upper_middle: 20, top: 20 },
    enemyEnabled: true,
    enemyRelativeSpeedMinPxS: 85,
    enemyRelativeSpeedMaxPxS: 140,
    enemyAltitudeBands: [
      { minFrac: 0.1, maxFrac: 0.2 },
      { minFrac: 0.22, maxFrac: 0.32 },
      { minFrac: 0.34, maxFrac: 0.42 },
    ],
    gapCoefficient: 0.95,
    maxGapCoefficient: 1.8,
    reactionTimeFloorS: 0.8,
    maxActiveTowers: 3,
    maxActiveEnemies: 1,
    patternWeights: {
      TOWER_SOLO: 12,
      TOWER_TOWER: 14,
      TOWER_ENEMY: 12,
      ENEMY_TOWER: 12,
      TALL_LOW: 10,
      LOW_ENEMY_MEDIUM: 8,
      ALTERNATING_CORRIDOR: 8,
      CENTER_CHOICE: 8,
      PROGRESSIVE_CLIMB: 6,
      PROGRESSIVE_DESCENT: 6,
      AIR_TRAFFIC_TRANSITION: 6,
      SPLIT_DECISION: 6,
    },
  },
  4: {
    tier: 4,
    towerHeightMinFrac: 0.28,
    towerHeightMaxFrac: 0.44,
    towerTallChance: 0.2,
    towerTallMinFrac: 0.44,
    towerTallMaxFrac: 0.5,
    verticalBandWeights: { bottom: 12, lower_middle: 18, center: 20, upper_middle: 24, top: 26 },
    enemyEnabled: true,
    enemyRelativeSpeedMinPxS: 85,
    enemyRelativeSpeedMaxPxS: 145,
    enemyAltitudeBands: [
      { minFrac: 0.1, maxFrac: 0.2 },
      { minFrac: 0.22, maxFrac: 0.32 },
      { minFrac: 0.34, maxFrac: 0.42 },
    ],
    gapCoefficient: 0.85,
    maxGapCoefficient: 1.75,
    reactionTimeFloorS: 0.75,
    maxActiveTowers: 4,
    maxActiveEnemies: 1,
    patternWeights: {
      TOWER_SOLO: 8,
      TOWER_TOWER: 10,
      TOWER_ENEMY: 14,
      ENEMY_TOWER: 14,
      TALL_LOW: 10,
      LOW_ENEMY_MEDIUM: 10,
      ALTERNATING_CORRIDOR: 10,
      CENTER_CHOICE: 8,
      PROGRESSIVE_CLIMB: 8,
      PROGRESSIVE_DESCENT: 8,
      AIR_TRAFFIC_TRANSITION: 8,
      SPLIT_DECISION: 8,
    },
  },
};

export function baseDifficultyProfile(tier: DifficultyTier): DifficultyProfile {
  return TIER_PROFILES[tier];
}

export function difficultyProfileForDistance(distanceM: number): DifficultyProfile {
  return baseDifficultyProfile(tierForDistance(distanceM));
}

export function applyMobileAdjustments(profile: DifficultyProfile): DifficultyProfile {
  return {
    ...profile,
    gapCoefficient: profile.gapCoefficient * 1.15,
    reactionTimeFloorS: profile.reactionTimeFloorS * 1.25,
    enemyAltitudeBands: profile.enemyAltitudeBands.slice(0, 2),
    maxActiveTowers: Math.max(1, profile.maxActiveTowers - 1),
    verticalBandWeights: {
      ...profile.verticalBandWeights,
      top: profile.verticalBandWeights.top * 0.5,
      upper_middle: profile.verticalBandWeights.upper_middle * 0.7,
    },
  };
}

// ── Spatial gap scheduling (Chromium-Dino-inspired) ──────────────────────

export function computeMinGapPx(
  obstacleWidthPx: number,
  worldSpeedPxPerS: number,
  baseSpeedPxPerS: number,
  baseGapPx: number,
  difficultyGapCoefficient: number,
): number {
  const speedFactor = baseSpeedPxPerS > 0 ? worldSpeedPxPerS / baseSpeedPxPerS : 1;
  return obstacleWidthPx * Math.max(1, speedFactor) + baseGapPx * difficultyGapCoefficient;
}

export function randomizeGap(rng: RandomSource, minGapPx: number, maxGapCoefficient: number): number {
  const spread = minGapPx * Math.max(0, maxGapCoefficient - 1);
  return minGapPx + rng() * spread;
}

export function reactionTimeSeconds(gapPx: number, closingSpeedPxPerS: number): number {
  if (closingSpeedPxPerS <= 0) return Infinity;
  return gapPx / closingSpeedPxPerS;
}

export function reactionTimeOk(gapPx: number, closingSpeedPxPerS: number, floorS: number): boolean {
  return reactionTimeSeconds(gapPx, closingSpeedPxPerS) >= floorS;
}

// ── Reachability — grounded in the real flight-model physics ────────────

export interface Interval {
  top: number;
  bottom: number;
}

export function sustainedClimbRatePxS(flapVyPxS: number, gravityPxS2: number, assumedFlapIntervalS: number): number {
  const rate = Math.abs(flapVyPxS) - 0.5 * gravityPxS2 * assumedFlapIntervalS;
  return Math.max(0, rate);
}

export function reachableMinY(y0: number, elapsedS: number, climbRatePxS: number, ceilingY: number): number {
  if (!Number.isFinite(y0)) return ceilingY;
  if (!Number.isFinite(elapsedS) || elapsedS <= 0) return Math.max(ceilingY, y0);
  return Math.max(ceilingY, y0 - climbRatePxS * elapsedS);
}

export function reachableMaxY(
  y0: number,
  vy0: number,
  elapsedS: number,
  gravityPxS2: number,
  maxFallVyPxS: number,
  groundY: number,
): number {
  if (!Number.isFinite(y0)) return groundY;
  if (!Number.isFinite(elapsedS) || elapsedS <= 0) return Math.min(groundY, y0);

  const t = elapsedS;
  const tCap = gravityPxS2 > 0 ? Math.max(0, (maxFallVyPxS - vy0) / gravityPxS2) : Infinity;

  let y: number;
  if (t <= tCap) {
    y = y0 + vy0 * t + 0.5 * gravityPxS2 * t * t;
  } else {
    const yAtCap = y0 + vy0 * tCap + 0.5 * gravityPxS2 * tCap * tCap;
    y = yAtCap + maxFallVyPxS * (t - tCap);
  }
  return Math.min(groundY, y);
}

export function freeVerticalIntervals(reachable: Interval, blocked: Interval, clearancePx: number): Interval[] {
  const blockedTop = blocked.top - clearancePx;
  const blockedBottom = blocked.bottom + clearancePx;
  const result: Interval[] = [];

  const aboveBottom = Math.min(reachable.bottom, blockedTop);
  if (aboveBottom - reachable.top > 0) result.push({ top: reachable.top, bottom: aboveBottom });

  const belowTop = Math.max(reachable.top, blockedBottom);
  if (reachable.bottom - belowTop > 0) result.push({ top: belowTop, bottom: reachable.bottom });

  return result;
}

export function intervalsWithMinHeight(intervals: readonly Interval[], minHeightPx: number): Interval[] {
  return intervals.filter((iv) => iv.bottom - iv.top >= minHeightPx);
}

export function chooseNearestInterval(intervals: readonly Interval[], nearY: number): Interval {
  let best = intervals[0];
  let bestDist = Infinity;
  for (const iv of intervals) {
    const clamped = Math.min(Math.max(nearY, iv.top), iv.bottom);
    const dist = Math.abs(clamped - nearY);
    if (dist < bestDist) {
      bestDist = dist;
      best = iv;
    }
  }
  return best;
}

export interface ReachabilityPhysics {
  gravityPxS2: number;
  climbRatePxS: number;
  maxFallVyPxS: number;
  ceilingY: number;
  groundY: number;
}

export interface ReachabilityResult {
  ok: boolean;
  freeIntervals: Interval[];
}

export function validateReachability(
  y0: number,
  vy0: number,
  elapsedS: number,
  physics: ReachabilityPhysics,
  blocked: Interval,
  clearancePx: number,
  minCorridorPx: number,
): ReachabilityResult {
  const reachable: Interval = {
    top: reachableMinY(y0, elapsedS, physics.climbRatePxS, physics.ceilingY),
    bottom: reachableMaxY(y0, vy0, elapsedS, physics.gravityPxS2, physics.maxFallVyPxS, physics.groundY),
  };
  const free = intervalsWithMinHeight(freeVerticalIntervals(reachable, blocked, clearancePx), minCorridorPx);
  return { ok: free.length > 0, freeIntervals: free };
}

// ── Adaptive tower geometry (height must adapt to vertical placement) ────

export interface TowerBox {
  top: number;
  bottom: number;
  height: number;
  grounded: boolean;
}

export function computeTowerBox(
  rng: RandomSource,
  band: VerticalBand,
  desiredHeightPx: number,
  ceilingY: number,
  groundY: number,
  topClearancePx: number,
): TowerBox {
  const playHeight = Math.max(0, groundY - ceilingY);
  const range = VERTICAL_BAND_CENTER_FRAC[band];
  const centerFrac = range.min + rng() * (range.max - range.min);
  const centerY = ceilingY + playHeight * centerFrac;

  let top: number;
  let bottom: number;
  if (band === "bottom") {
    bottom = groundY;
    top = bottom - desiredHeightPx;
  } else {
    top = centerY - desiredHeightPx / 2;
    bottom = centerY + desiredHeightPx / 2;
  }

  const minTop = ceilingY + topClearancePx;
  if (top < minTop) top = minTop;
  if (bottom > groundY) bottom = groundY;
  if (bottom < top) bottom = top;

  return { top, bottom, height: bottom - top, grounded: bottom >= groundY - 0.5 };
}

// ── Enemy vs. skyscraper safety ──────────────────────────────────────────
export function altitudeIsSafeAgainstIntervals(
  candidateY: number,
  hullHalfH: number,
  blockedIntervals: readonly Interval[],
  safetyMarginPx: number,
): boolean {
  const top = candidateY - hullHalfH - safetyMarginPx;
  const bottom = candidateY + hullHalfH + safetyMarginPx;
  for (const iv of blockedIntervals) {
    if (bottom > iv.top && top < iv.bottom) return false;
  }
  return true;
}

// ── Anti-repetition selection ────────────────────────────────────────────

export type HeightBand = "low" | "mid" | "tall";

export function fracForBand(rng: RandomSource, profile: DifficultyProfile, band: HeightBand): number {
  if (band === "tall") {
    return profile.towerTallMinFrac + rng() * (profile.towerTallMaxFrac - profile.towerTallMinFrac);
  }
  const mid = (profile.towerHeightMinFrac + profile.towerHeightMaxFrac) / 2;
  return band === "low"
    ? profile.towerHeightMinFrac + rng() * (mid - profile.towerHeightMinFrac)
    : mid + rng() * (profile.towerHeightMaxFrac - mid);
}

export function pickHeightBand(
  rng: RandomSource,
  profile: DifficultyProfile,
  recentBands: readonly HeightBand[],
  maxConsecutive = 2,
): { band: HeightBand; frac: number } {
  const lastTwo = recentBands.slice(-maxConsecutive);
  const bandBlocked = lastTwo.length === maxConsecutive && lastTwo.every((b) => b === lastTwo[0]) ? lastTwo[0] : null;

  const wantsTall = profile.towerTallChance > 0 && rng() < profile.towerTallChance && bandBlocked !== "tall";
  if (wantsTall) return { band: "tall", frac: fracForBand(rng, profile, "tall") };

  let band: HeightBand = rng() < 0.5 ? "low" : "mid";
  if (band === bandBlocked) band = band === "low" ? "mid" : "low";
  return { band, frac: fracForBand(rng, profile, band) };
}

export function pickVerticalBand(
  rng: RandomSource,
  profile: DifficultyProfile,
  recentBands: readonly VerticalBand[],
  maxConsecutive = 2,
): VerticalBand {
  const lastTwo = recentBands.slice(-maxConsecutive);
  const blocked = lastTwo.length === maxConsecutive && lastTwo.every((b) => b === lastTwo[0]) ? lastTwo[0] : null;

  const weighted = Object.entries(profile.verticalBandWeights) as [VerticalBand, number][];
  const entries = weighted.filter(([band, w]) => w > 0 && band !== blocked);
  const total = entries.reduce((sum, [, w]) => sum + w, 0);

  if (total <= 0) {
    const fallback = weighted.filter(([, w]) => w > 0);
    if (fallback.length === 0) return "bottom";
    return fallback[Math.floor(rng() * fallback.length)][0];
  }

  let r = rng() * total;
  for (const [band, w] of entries) {
    r -= w;
    if (r <= 0) return band;
  }
  return entries[entries.length - 1][0];
}

export function pickTowerVariant(rng: RandomSource, variantCount: number, recentVariants: readonly number[], maxConsecutive = 2): number {
  const lastTwo = recentVariants.slice(-maxConsecutive);
  const blocked = lastTwo.length === maxConsecutive && lastTwo.every((v) => v === lastTwo[0]) ? lastTwo[0] : -1;
  let pick = Math.floor(rng() * variantCount);
  if (pick === blocked) pick = (pick + 1 + Math.floor(rng() * (variantCount - 1))) % variantCount;
  return pick;
}

export function pickEnemyAltitudeBandIndex(rng: RandomSource, profile: DifficultyProfile, recentIndices: readonly number[], maxConsecutive = 2): number {
  const count = profile.enemyAltitudeBands.length;
  if (count === 0) return -1;
  const lastTwo = recentIndices.slice(-maxConsecutive);
  const blocked = lastTwo.length === maxConsecutive && lastTwo.every((v) => v === lastTwo[0]) ? lastTwo[0] : -1;
  let pick = Math.floor(rng() * count);
  if (pick === blocked && count > 1) pick = (pick + 1) % count;
  return pick;
}

export function pickEnemyRelativeSpeed(rng: RandomSource, profile: DifficultyProfile): number {
  const { enemyRelativeSpeedMinPxS: min, enemyRelativeSpeedMaxPxS: max } = profile;
  if (max <= min) return min;
  return min + rng() * (max - min);
}

// ── Mixed challenge patterns ──────────────────────────────────────────────

export interface PatternSlot {
  kind: "tower" | "enemy";
  band?: "low" | "mid" | "tall";
  verticalBand?: VerticalBand;
}

export interface Pattern {
  type: PatternType;
  slots: readonly PatternSlot[];
}

const PATTERN_SLOTS: Readonly<Record<PatternType, readonly PatternSlot[]>> = {
  TOWER_SOLO: [{ kind: "tower" }],
  TOWER_TOWER: [
    { kind: "tower", band: "low" },
    { kind: "tower", band: "mid" },
  ],
  TOWER_ENEMY: [
    { kind: "tower", band: "mid" },
    { kind: "enemy" },
  ],
  ENEMY_TOWER: [{ kind: "enemy" }, { kind: "tower", band: "mid" }],
  TALL_LOW: [
    { kind: "tower", band: "tall" },
    { kind: "tower", band: "low" },
  ],
  LOW_ENEMY_MEDIUM: [
    { kind: "tower", band: "low" },
    { kind: "enemy" },
    { kind: "tower", band: "mid" },
  ],
  // Bottom, then top — a full vertical swing across one corridor, gap-timed
  // by the reachability chain rather than a fixed offset.
  ALTERNATING_CORRIDOR: [
    { kind: "tower", band: "mid", verticalBand: "bottom" },
    { kind: "tower", band: "mid", verticalBand: "top" },
  ],
  CENTER_CHOICE: [{ kind: "tower", band: "mid", verticalBand: "center" }],
  PROGRESSIVE_CLIMB: [
    { kind: "tower", band: "low", verticalBand: "bottom" },
    { kind: "tower", band: "low", verticalBand: "lower_middle" },
    { kind: "tower", band: "low", verticalBand: "center" },
  ],
  PROGRESSIVE_DESCENT: [
    { kind: "tower", band: "low", verticalBand: "top" },
    { kind: "tower", band: "low", verticalBand: "upper_middle" },
    { kind: "tower", band: "low", verticalBand: "center" },
  ],
  AIR_TRAFFIC_TRANSITION: [
    { kind: "tower", band: "mid", verticalBand: "bottom" },
    { kind: "enemy" },
    { kind: "tower", band: "mid", verticalBand: "top" },
  ],
  SPLIT_DECISION: [
    { kind: "tower", band: "mid", verticalBand: "center" },
    { kind: "tower", band: "low", verticalBand: "lower_middle" },
  ],
};

export function choosePattern(rng: RandomSource, profile: DifficultyProfile): Pattern {
  const entries = (Object.entries(profile.patternWeights) as [PatternType, number][]).filter(([type, weight]) => {
    if (weight <= 0) return false;
    if (!profile.enemyEnabled && PATTERN_SLOTS[type].some((s) => s.kind === "enemy")) return false;
    return true;
  });

  const total = entries.reduce((sum, [, w]) => sum + w, 0);
  if (total <= 0) return { type: "TOWER_SOLO", slots: PATTERN_SLOTS.TOWER_SOLO };

  let r = rng() * total;
  for (const [type, weight] of entries) {
    r -= weight;
    if (r <= 0) return { type, slots: PATTERN_SLOTS[type] };
  }
  const [fallbackType] = entries[entries.length - 1];
  return { type: fallbackType, slots: PATTERN_SLOTS[fallbackType] };
}
