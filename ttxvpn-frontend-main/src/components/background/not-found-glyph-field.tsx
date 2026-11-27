"use client";

import { useEffect, useRef } from "react";
import { fitCanvasToParent } from "@/lib/canvas-scene";
import { startFrameLoop } from "@/lib/frame-loop";
import { siteCanvasFont } from "@/lib/branding-fonts";
import { useDocumentSiteTheme } from "@/hooks/use-site-theme";

// ── Types ──────────────────────────────────────────────────────────────────

interface Glyph {
  x: number;
  y: number;
  char: string;
  baseOpacity: number;
  targetOpacity: number;
  nextTargetAt: number;
  nextSwapAt: number;
  isEasterEgg: boolean;
  reactsRed: boolean;
  reactsSwap: boolean;
  lastReactSwapAt: number;
}

// ── Config ─────────────────────────────────────────────────────────────────

const GLYPH_CHARS = ["0", "1", "/", "\\", "<", ">", "{", "}", "[", "]", ":", ";", ".", "+", "-", "*", "#"];
const EASTER_EGG_CHARS = ["T", "W", "E", "N", "T", "U", "R"];
const EASTER_EGG_CHANCE = 0.015;

const CELL = 42; // grid pitch, px
const JITTER = 10; // per-cell position jitter, px
const FONT_SIZE = 13;

const POINTER_RADIUS = 130;
const GLYPH_FIELD_FPS = 20;
const GLYPH_FIELD_IDLE_FPS = 10;

// ── Factories ──────────────────────────────────────────────────────────────

function randomChar(): { char: string; isEasterEgg: boolean } {
  if (Math.random() < EASTER_EGG_CHANCE) {
    return { char: EASTER_EGG_CHARS[Math.floor(Math.random() * EASTER_EGG_CHARS.length)], isEasterEgg: true };
  }
  return { char: GLYPH_CHARS[Math.floor(Math.random() * GLYPH_CHARS.length)], isEasterEgg: false };
}

function makeGlyph(col: number, row: number, now: number): Glyph {
  const { char, isEasterEgg } = randomChar();
  const maxOpacity = Math.random() * 0.16 + 0.05;
  return {
    x: col * CELL + CELL / 2 + (Math.random() * 2 - 1) * JITTER,
    y: row * CELL + CELL / 2 + (Math.random() * 2 - 1) * JITTER,
    char,
    baseOpacity: Math.random() * maxOpacity,
    targetOpacity: maxOpacity,
    nextTargetAt: now + 6000 + Math.random() * 10000,
    nextSwapAt: now + 8000 + Math.random() * 12000,
    isEasterEgg,
    reactsRed: !isEasterEgg && Math.random() < 0.3,
    reactsSwap: Math.random() < 0.25,
    lastReactSwapAt: 0,
  };
}

// ── Component ──────────────────────────────────────────────────────────────

export function NotFoundGlyphField() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const theme = useDocumentSiteTheme();

  useEffect(() => {
    if (!canvasRef.current) return;
    const canvas: HTMLCanvasElement = canvasRef.current;
    const maybeCtx = canvas.getContext("2d");
    if (!maybeCtx) return;
    const ctx: CanvasRenderingContext2D = maybeCtx;

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pointerFine = window.matchMedia("(pointer: fine)").matches;
    const ink = theme === "light" ? "0,0,0" : "255,255,255";

    let glyphs: Glyph[] = [];
    let width = 0;
    let height = 0;

    const pointer = { x: -9999, y: -9999, influence: 0, active: false };
    let pointerIdleTimeout: ReturnType<typeof setTimeout>;

    // ── Setup ──────────────────────────────────────────────────────────────

    function buildGrid(now: number) {
      const cols = Math.ceil(width / CELL) + 1;
      const rows = Math.ceil(height / CELL) + 1;
      const next: Glyph[] = [];
      for (let row = 0; row < rows; row++) {
        for (let col = 0; col < cols; col++) {
          next.push(makeGlyph(col, row, now));
        }
      }
      glyphs = next;
    }

    function resize() {
      const size = fitCanvasToParent(canvas, ctx);
      width = size.width;
      height = size.height;
      buildGrid(performance.now());
    }

    // ── Negative-space: field calms down under the 404 digits, thickens
    // slightly around them — no literal text outline, just a density curve. ──

    function densityFactor(x: number, y: number) {
      const cx = width / 2;
      const cy = height / 2;
      const ew = Math.min(width * 0.55, 760) / 2;
      const eh = Math.min(height * 0.5, 300) / 2;
      const nd = Math.sqrt(((x - cx) / ew) ** 2 + ((y - cy) / eh) ** 2);
      if (nd < 0.7) return 0.32;
      if (nd < 1.15) return 1.3;
      return 1;
    }

    // ── Draw ───────────────────────────────────────────────────────────────

    function draw(now: number) {
      ctx.clearRect(0, 0, width, height);
      ctx.font = siteCanvasFont(FONT_SIZE);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";

      for (const g of glyphs) {
        let opacity = g.baseOpacity * densityFactor(g.x, g.y);
        let drawX = g.x;
        let drawY = g.y;
        let red = 0;

        if (!reduceMotion && pointerFine && pointer.influence > 0.001) {
          const dx = g.x - pointer.x;
          const dy = g.y - pointer.y;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < POINTER_RADIUS) {
            const p = (1 - dist / POINTER_RADIUS) * pointer.influence;
            opacity = Math.min(0.9, opacity + p * 0.35);
            if (g.reactsRed) red = p;
            if (dist > 0) {
              drawX += (dx / dist) * p * 3;
              drawY += (dy / dist) * p * 3;
            }
            if (g.reactsSwap && p > 0.55 && now - g.lastReactSwapAt > 4000) {
              const swapped = randomChar();
              g.char = swapped.char;
              g.lastReactSwapAt = now;
            }
          }
        }

        if (g.isEasterEgg) {
          ctx.fillStyle = `rgba(${ink},${opacity * 1.1})`;
        } else if (red > 0.05) {
          ctx.fillStyle = `rgba(220,38,38,${Math.min(0.85, opacity + red * 0.3)})`;
        } else {
          ctx.fillStyle = `rgba(${ink},${opacity})`;
        }

        ctx.fillText(g.char, drawX, drawY);
      }
    }

    // ── Update ─────────────────────────────────────────────────────────────

    function update(now: number) {
      pointer.influence += ((pointer.active ? 1 : 0) - pointer.influence) * 0.08;

      if (reduceMotion) return;

      for (const g of glyphs) {
        if (now > g.nextTargetAt) {
          g.targetOpacity = Math.random() * 0.2;
          g.nextTargetAt = now + 6000 + Math.random() * 10000;
        }
        g.baseOpacity += (g.targetOpacity - g.baseOpacity) * 0.01;

        if (now > g.nextSwapAt) {
          const swapped = randomChar();
          g.char = swapped.char;
          g.isEasterEgg = swapped.isEasterEgg;
          g.nextSwapAt = now + 8000 + Math.random() * 12000;
        }
      }
    }

    let resizeTimeout: ReturnType<typeof setTimeout>;
    function onResize() {
      clearTimeout(resizeTimeout);
      resizeTimeout = setTimeout(resize, 200);
    }

    function onMouseMove(e: MouseEvent) {
      const rect = canvas.getBoundingClientRect();
      pointer.x = e.clientX - rect.left;
      pointer.y = e.clientY - rect.top;
      pointer.active = true;
      clearTimeout(pointerIdleTimeout);
      pointerIdleTimeout = setTimeout(() => {
        pointer.active = false;
      }, 400);
    }

    resize();
    draw(performance.now());
    window.addEventListener("resize", onResize);
    if (pointerFine && !reduceMotion) {
      window.addEventListener("mousemove", onMouseMove);
    }
    const stopLoop = startFrameLoop((timestamp) => {
      update(timestamp);
      draw(timestamp);
    }, { fps: GLYPH_FIELD_FPS, idleFps: GLYPH_FIELD_IDLE_FPS });

    return () => {
      stopLoop();
      clearTimeout(resizeTimeout);
      clearTimeout(pointerIdleTimeout);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("mousemove", onMouseMove);
    };
  }, [theme]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden
      className="absolute inset-0 pointer-events-none"
    />
  );
}
