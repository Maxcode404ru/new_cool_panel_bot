"use client";

import { useEffect, useRef } from "react";
import { fitCanvasToViewport } from "@/lib/canvas-scene";
import { startFrameLoop } from "@/lib/frame-loop";
import type { ResolvedSiteTheme } from "@/hooks/use-site-theme";
import {
  STARFIELD_FPS,
  STARFIELD_IDLE_FPS,
  starCountForViewport,
  starSpriteRadius,
} from "@/lib/starfield";

// ── Types ──────────────────────────────────────────────────────────────────

type StarTier = 0 | 1 | 2;

interface Star {
  x: number;
  y: number;
  radius: number;
  baseOpacity: number;
  twinkleSpeed: number;
  twinklePhase: number;
  tier: StarTier;
}

interface ShootingStar {
  x: number;
  y: number;
  vx: number;
  vy: number;
  speed: number;
  trailLength: number;
  life: number;
}

interface Sprite {
  image: HTMLCanvasElement;
  size: number;
}

// ── Config ─────────────────────────────────────────────────────────────────

type TierConfig = { glowBlur: number; glowColor: string; minOpacity: number; twinkle: number };

interface StarPalette {
  fill: string;
  headGlow: string;
  headShadow: string;
  shootingRgb: string;
  tiers: Record<StarTier, TierConfig>;
}

const STAR_PALETTES: Record<ResolvedSiteTheme, StarPalette> = {
  dark: {
    fill: "#ffffff",
    headGlow: "rgba(255,255,255,0.95)",
    headShadow: "rgba(255,255,255,0.95)",
    shootingRgb: "255,255,255",
    tiers: {
      0: { glowBlur: 0, glowColor: "transparent", minOpacity: 0.05, twinkle: 0.12 },
      1: { glowBlur: 4, glowColor: "rgba(210,220,255,0.7)", minOpacity: 0.1, twinkle: 0.18 },
      2: { glowBlur: 9, glowColor: "rgba(200,215,255,0.9)", minOpacity: 0.2, twinkle: 0.25 },
    },
  },
  light: {
    fill: "#000000",
    headGlow: "rgba(0,0,0,0.55)",
    headShadow: "rgba(0,0,0,0.55)",
    shootingRgb: "0,0,0",
    tiers: {
      0: { glowBlur: 0, glowColor: "transparent", minOpacity: 0.04, twinkle: 0.1 },
      1: { glowBlur: 3, glowColor: "rgba(0,0,0,0.32)", minOpacity: 0.08, twinkle: 0.15 },
      2: { glowBlur: 7, glowColor: "rgba(0,0,0,0.4)", minOpacity: 0.16, twinkle: 0.21 },
    },
  },
};

const SOFTEN_SIGMA = 0.7;
const HEAD_RADIUS = 1.8;
const HEAD_GLOW_BLUR = 12;
const FRAMES_PER_SECOND_REFERENCE = 60;
const MAX_SHOOTING = 2;
const SPAWN_MIN = 3500;
const SPAWN_MAX = 6500;

// ── Factories ──────────────────────────────────────────────────────────────

function makeStar(w: number, h: number): Star {
  const radius = Math.random() * 1.3 + 0.25;
  const tier: StarTier = radius > 1.2 ? 2 : radius > 0.85 ? 1 : 0;
  return {
    x: Math.random() * w,
    y: Math.random() * h,
    radius,
    baseOpacity: Math.random() * 0.45 + 0.3,
    twinkleSpeed: Math.random() * 0.012 + 0.004,
    twinklePhase: Math.random() * Math.PI * 2,
    tier,
  };
}

function makeShootingStar(w: number, h: number): ShootingStar {
  const angle = (Math.PI / 180) * (Math.random() * 35 + 15);
  const speed = Math.random() * 6 + 5;
  return {
    x: Math.random() * w * 0.75,
    y: Math.random() * h * 0.45,
    vx: Math.cos(angle) * speed,
    vy: Math.sin(angle) * speed,
    speed,
    trailLength: Math.random() * 100 + 70,
    life: 1,
  };
}

// ── Sprites ────────────────────────────────────────────────────────────────

function createGlowSprite(
  radius: number,
  glowBlur: number,
  glowColor: string,
  fillColor: string,
  dpr: number,
): Sprite {
  const glowReach = (glowBlur + SOFTEN_SIGMA * 2 * dpr) / dpr;
  const size = Math.ceil((radius + glowReach * 1.5 + 2) * 2);
  const image = document.createElement("canvas");
  image.width = Math.ceil(size * dpr);
  image.height = image.width;
  const sprite = image.getContext("2d");
  if (!sprite) return { image, size };

  sprite.setTransform(dpr, 0, 0, dpr, 0, 0);
  sprite.filter = `blur(${SOFTEN_SIGMA * dpr}px)`;
  if (glowBlur > 0) {
    sprite.shadowColor = glowColor;
    sprite.shadowBlur = glowBlur;
  }
  sprite.beginPath();
  sprite.arc(size / 2, size / 2, radius, 0, Math.PI * 2);
  sprite.fillStyle = fillColor;
  sprite.fill();

  return { image, size };
}

// ── Component ──────────────────────────────────────────────────────────────

export function Starfield({ theme }: { theme: ResolvedSiteTheme }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    if (!canvasRef.current) return;
    const canvas: HTMLCanvasElement = canvasRef.current;
    const palette = STAR_PALETTES[theme];
    const maybeCtx = canvas.getContext("2d");
    if (!maybeCtx) return;
    const ctx: CanvasRenderingContext2D = maybeCtx;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let width = 0;
    let height = 0;
    let dpr = 1;
    let stars: Star[] = [];
    const shooting: ShootingStar[] = [];
    const sprites = new Map<string, Sprite>();
    let headSprite: Sprite | null = null;
    let lastSpawn = 0;
    let nextDelay = SPAWN_MIN + Math.random() * (SPAWN_MAX - SPAWN_MIN);

    // ── Setup ──────────────────────────────────────────────────────────────

    function spriteFor(star: Star): Sprite {
      const radius = starSpriteRadius(star.radius);
      const key = `${star.tier}:${radius}`;
      let sprite = sprites.get(key);
      if (!sprite) {
        const tier = palette.tiers[star.tier];
        sprite = createGlowSprite(radius, tier.glowBlur, tier.glowColor, palette.fill, dpr);
        sprites.set(key, sprite);
      }
      return sprite;
    }

    function resize() {
      const previousWidth = width;
      const previousHeight = height;
      const size = fitCanvasToViewport(canvas, ctx);
      width = size.width;
      height = size.height;
      if (size.dpr !== dpr || !headSprite) {
        dpr = size.dpr;
        sprites.clear();
        headSprite = createGlowSprite(
          HEAD_RADIUS,
          HEAD_GLOW_BLUR,
          palette.headShadow,
          palette.headGlow,
          dpr,
        );
      }
      const targetStarCount = starCountForViewport(width, height);

      if (previousWidth === 0 || previousHeight === 0) {
        stars = Array.from({ length: targetStarCount }, () => makeStar(width, height));
        return;
      }

      const scaleX = width / previousWidth;
      const scaleY = height / previousHeight;
      for (const star of stars) {
        star.x *= scaleX;
        star.y *= scaleY;
      }
      for (const shootingStar of shooting) {
        shootingStar.x *= scaleX;
        shootingStar.y *= scaleY;
        shootingStar.vx *= scaleX;
        shootingStar.vy *= scaleY;
      }

      while (stars.length < targetStarCount) {
        stars.push(makeStar(width, height));
      }
      if (stars.length > targetStarCount) {
        stars.length = targetStarCount;
      }
    }

    // ── Draw ───────────────────────────────────────────────────────────────

    function drawStars(timestamp: number) {
      const referenceFrame = (timestamp / 1000) * FRAMES_PER_SECOND_REFERENCE;
      for (const star of stars) {
        const tier = palette.tiers[star.tier];
        const opacity = Math.max(tier.minOpacity, Math.min(1,
          star.baseOpacity + Math.sin(referenceFrame * star.twinkleSpeed + star.twinklePhase) * tier.twinkle,
        ));
        const sprite = spriteFor(star);
        const half = sprite.size / 2;
        ctx.globalAlpha = opacity;
        ctx.drawImage(sprite.image, star.x - half, star.y - half, sprite.size, sprite.size);
      }
      ctx.globalAlpha = 1;
    }

    function drawShooting() {
      for (const star of shooting) {
        const steps = star.trailLength / star.speed;
        const tailX = star.x - star.vx * steps;
        const tailY = star.y - star.vy * steps;

        const gradient = ctx.createLinearGradient(tailX, tailY, star.x, star.y);
        gradient.addColorStop(0, `rgba(${palette.shootingRgb},0)`);
        gradient.addColorStop(0.55, `rgba(${palette.shootingRgb},${star.life * 0.2})`);
        gradient.addColorStop(1, `rgba(${palette.shootingRgb},${star.life * 0.85})`);

        ctx.beginPath();
        ctx.moveTo(tailX, tailY);
        ctx.lineTo(star.x, star.y);
        ctx.strokeStyle = gradient;
        ctx.lineWidth = star.life * 1.8;
        ctx.stroke();

        if (headSprite) {
          const size = headSprite.size * star.life;
          ctx.globalAlpha = star.life * 0.9;
          ctx.drawImage(headSprite.image, star.x - size / 2, star.y - size / 2, size, size);
          ctx.globalAlpha = 1;
        }
      }
    }

    // ── Update ─────────────────────────────────────────────────────────────

    function updateShooting(timestamp: number, deltaSeconds: number) {
      if (timestamp - lastSpawn > nextDelay && shooting.length < MAX_SHOOTING) {
        shooting.push(makeShootingStar(width, height));
        lastSpawn = timestamp;
        nextDelay = SPAWN_MIN + Math.random() * (SPAWN_MAX - SPAWN_MIN);
      }

      const steps = deltaSeconds * FRAMES_PER_SECOND_REFERENCE;
      for (let i = shooting.length - 1; i >= 0; i--) {
        const star = shooting[i];
        star.x += star.vx * steps;
        star.y += star.vy * steps;
        star.life -= 0.007 * steps;
        if (star.life <= 0 || star.x > width + 120 || star.y > height + 80) {
          shooting.splice(i, 1);
        }
      }
    }

    function render(timestamp: number) {
      ctx.clearRect(0, 0, width, height);
      drawStars(timestamp);
      drawShooting();
    }

    // ── Lifecycle ──────────────────────────────────────────────────────────

    let resizeTimeout: ReturnType<typeof setTimeout>;
    function onResize() {
      clearTimeout(resizeTimeout);
      resizeTimeout = setTimeout(() => {
        resize();
        if (reduceMotion) render(0);
      }, 200);
    }

    resize();
    window.addEventListener("resize", onResize);
    let stopLoop = () => {};
    if (reduceMotion) {
      render(0);
    } else {
      stopLoop = startFrameLoop((timestamp, deltaSeconds) => {
        updateShooting(timestamp, deltaSeconds);
        render(timestamp);
      }, { fps: STARFIELD_FPS, idleFps: STARFIELD_IDLE_FPS });
    }

    return () => {
      stopLoop();
      clearTimeout(resizeTimeout);
      window.removeEventListener("resize", onResize);
    };
  }, [theme]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden
      className="fixed inset-0 pointer-events-none -z-10"
    />
  );
}
