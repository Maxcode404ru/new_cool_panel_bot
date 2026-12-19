"use client";

import { sharedCookieDomain } from "./shared-cookie-domain";

const DISTANCE_COOKIE = "twentur_nightflight_best_distance";
const TIME_COOKIE = "twentur_nightflight_best_time";
const LEGACY_DISTANCE_COOKIE = "twentur_503_best_distance";
const LEGACY_TIME_COOKIE = "twentur_503_best_time";

const MAX_AGE = 60 * 60 * 24 * 365 * 5; // 5 years

function sanitizeCookieValue(raw: unknown): number | null {
  const n = typeof raw === "number" ? raw : Number(raw);
  if (!Number.isFinite(n) || n < 0 || n > Number.MAX_SAFE_INTEGER) return null;
  return Math.round(n);
}

function readCookieNumber(name: string): number {
  if (typeof document === "undefined") return 0;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=(\\d+)`));
  if (!match) return 0;
  return sanitizeCookieValue(match[1]) ?? 0;
}

function writeCookieNumber(name: string, value: number) {
  const safeValue = sanitizeCookieValue(value);
  if (safeValue === null) return;
  const domain = sharedCookieDomain();
  const domainAttr = domain ? `; Domain=${domain}` : "";
  const secure = typeof location !== "undefined" && location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${name}=${safeValue}; Path=/${domainAttr}; Max-Age=${MAX_AGE}; SameSite=Lax${secure}`;
}

function expireLegacyCookie(name: string) {
  document.cookie = `${name}=; Path=/; Max-Age=0; SameSite=Lax`;
}

let migrated = false;

function ensureMigrated() {
  if (migrated || typeof document === "undefined") return;
  migrated = true;

  const legacyDistance = readCookieNumber(LEGACY_DISTANCE_COOKIE);
  if (legacyDistance > 0) {
    const sharedDistance = readCookieNumber(DISTANCE_COOKIE);
    if (legacyDistance > sharedDistance) writeCookieNumber(DISTANCE_COOKIE, legacyDistance);
    expireLegacyCookie(LEGACY_DISTANCE_COOKIE);
  }

  const legacyTime = readCookieNumber(LEGACY_TIME_COOKIE);
  if (legacyTime > 0) {
    const sharedTime = readCookieNumber(TIME_COOKIE);
    if (legacyTime > sharedTime) writeCookieNumber(TIME_COOKIE, legacyTime);
    expireLegacyCookie(LEGACY_TIME_COOKIE);
  }
}

export interface GameRecords {
  bestDistanceM: number;
  bestTimeMs: number;
}

export function readRecords(): GameRecords {
  ensureMigrated();
  return {
    bestDistanceM: readCookieNumber(DISTANCE_COOKIE),
    bestTimeMs: readCookieNumber(TIME_COOKIE),
  };
}

// Each record is independent — a run that sets the distance record and one
// that sets the time record are not necessarily the same run.
export function maybeSaveDistance(distanceM: number): boolean {
  ensureMigrated();
  const safeDistance = sanitizeCookieValue(distanceM);
  if (safeDistance === null) return false;
  const current = readCookieNumber(DISTANCE_COOKIE);
  if (safeDistance <= current) return false;
  writeCookieNumber(DISTANCE_COOKIE, safeDistance);
  return true;
}

export function maybeSaveTime(timeMs: number): boolean {
  ensureMigrated();
  const safeTime = sanitizeCookieValue(timeMs);
  if (safeTime === null) return false;
  const current = readCookieNumber(TIME_COOKIE);
  if (safeTime <= current) return false;
  writeCookieNumber(TIME_COOKIE, safeTime);
  return true;
}
