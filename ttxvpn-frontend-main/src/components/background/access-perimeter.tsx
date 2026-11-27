"use client";

import { useEffect, useRef } from "react";
import { fitCanvasToParent } from "@/lib/canvas-scene";
import { startFrameLoop } from "@/lib/frame-loop";
import { useDocumentSiteTheme } from "@/hooks/use-site-theme";

// ── Types ──────────────────────────────────────────────────────────────────

interface Marker {
  s: number; // position along the perimeter, arc-length px
}

// ── Config ─────────────────────────────────────────────────────────────────

const MARKER_LENGTH = 100;
const MARKER_SEGMENT_STEP = 4; // px of arc-length per sampled point — keeps corners smooth
const BASE_SPEED = 16; // px/s, shared by every marker
const SPEED_WOBBLE = 0.35; // ± fraction of BASE_SPEED
const CYCLE_FREQ = 0.0002; // rad/ms — shared speed pulse, same phase for all markers
const FRAME_INSET = 0.5;
const FRAME_RADIUS = 12;
const PERIMETER_FPS = 30;
const PERIMETER_IDLE_FPS = 12;

// ── Rounded-rect perimeter parametrization ──────────────────────────────────

function metrics(w: number, h: number, r: number) {
  const straightW = w - 2 * r;
  const straightH = h - 2 * r;
  const arc = (Math.PI / 2) * r;
  const total = 2 * straightW + 2 * straightH + 4 * arc;
  return { straightW, straightH, arc, total };
}

// Walks the perimeter clockwise from the top-left corner's end, returns the
// point + tangent angle at arc-length s (wraps mod total).
function pointAtArcLength(s: number, cx: number, cy: number, w: number, h: number, r: number) {
  const { straightW, straightH, arc, total } = metrics(w, h, r);
  let d = ((s % total) + total) % total;
  const left = cx - w / 2;
  const top = cy - h / 2;

  if (d < straightW) return { x: left + r + d, y: top, angle: 0 };
  d -= straightW;

  if (d < arc) {
    const a = -Math.PI / 2 + (d / arc) * (Math.PI / 2);
    return { x: left + w - r + r * Math.cos(a), y: top + r + r * Math.sin(a), angle: a + Math.PI / 2 };
  }
  d -= arc;

  if (d < straightH) return { x: left + w, y: top + r + d, angle: Math.PI / 2 };
  d -= straightH;

  if (d < arc) {
    const a = (d / arc) * (Math.PI / 2);
    return { x: left + w - r + r * Math.cos(a), y: top + h - r + r * Math.sin(a), angle: a + Math.PI / 2 };
  }
  d -= arc;

  if (d < straightW) return { x: left + w - r - d, y: top + h, angle: Math.PI };
  d -= straightW;

  if (d < arc) {
    const a = Math.PI / 2 + (d / arc) * (Math.PI / 2);
    return { x: left + r + r * Math.cos(a), y: top + h - r + r * Math.sin(a), angle: a + Math.PI / 2 };
  }
  d -= arc;

  if (d < straightH) return { x: left, y: top + h - r - d, angle: -Math.PI / 2 };
  d -= straightH;

  const a = Math.PI + (d / arc) * (Math.PI / 2);
  return { x: left + r + r * Math.cos(a), y: top + r + r * Math.sin(a), angle: a + Math.PI / 2 };
}

function makeMarkers(count: number, total: number): Marker[] {
  return Array.from({ length: count }, (_, i) => ({ s: (total / count) * i }));
}

// ── Component ──────────────────────────────────────────────────────────────

interface AccessPerimeterProps {
  edge?: boolean;
  tone?: "red" | "yellow";
}

export function AccessPerimeter({ edge = false, tone = "red" }: AccessPerimeterProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const theme = useDocumentSiteTheme();

  useEffect(() => {
    if (!canvasRef.current) return;
    const canvas: HTMLCanvasElement = canvasRef.current;
    const maybeCtx = canvas.getContext("2d");
    if (!maybeCtx) return;
    const ctx: CanvasRenderingContext2D = maybeCtx;

    const color = tone === "yellow" ? "234,179,8" : "220,38,38";
    const frameInk = theme === "light" ? "0,0,0" : "255,255,255";
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let width = 0;
    let height = 0;
    let cx = 0;
    let cy = 0;
    let rectW = 0;
    let rectH = 0;
    let radius = 0;
    let total = 0;
    let markers: Marker[] = [];

    // ── Setup ──────────────────────────────────────────────────────────────

    function resize() {
      const size = fitCanvasToParent(canvas, ctx);
      width = size.width;
      height = size.height;

      cx = width / 2;
      cy = height / 2;
      const marginX = edge ? FRAME_INSET : Math.max(24, width * 0.08);
      const marginY = edge ? FRAME_INSET : Math.max(40, height * 0.1);
      rectW = Math.max(1, Math.min(width - marginX * 2, edge ? width - marginX * 2 : 860));
      rectH = Math.max(1, Math.min(height - marginY * 2, edge ? height - marginY * 2 : 560));
      radius = edge ? Math.min(FRAME_RADIUS, rectW / 2, rectH / 2) : Math.min(40, rectW * 0.06, rectH * 0.09);

      total = metrics(rectW, rectH, radius).total;

      const count = width < 640 ? 3 : 5;
      markers = makeMarkers(count, total);
    }

    // ── Draw ───────────────────────────────────────────────────────────────

    function drawPerimeter() {
      ctx.beginPath();
      ctx.roundRect(cx - rectW / 2, cy - rectH / 2, rectW, rectH, radius);
      ctx.strokeStyle = `rgba(${frameInk},0.08)`;
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    function drawMarker(m: Marker) {
      const half = MARKER_LENGTH / 2;
      const start = pointAtArcLength(m.s - half, cx, cy, rectW, rectH, radius);
      const end = pointAtArcLength(m.s + half, cx, cy, rectW, rectH, radius);

      const grad = ctx.createLinearGradient(start.x, start.y, end.x, end.y);
      grad.addColorStop(0, `rgba(${color},0)`);
      grad.addColorStop(0.5, `rgba(${color},0.9)`);
      grad.addColorStop(1, `rgba(${color},0)`);

      ctx.save();
      ctx.shadowColor = `rgba(${color},0.7)`;
      ctx.shadowBlur = 8;
      ctx.beginPath();
      ctx.moveTo(start.x, start.y);
      const steps = Math.ceil(MARKER_LENGTH / MARKER_SEGMENT_STEP);
      for (let i = 1; i <= steps; i++) {
        const s = m.s - half + (MARKER_LENGTH * i) / steps;
        const p = pointAtArcLength(s, cx, cy, rectW, rectH, radius);
        ctx.lineTo(p.x, p.y);
      }
      ctx.strokeStyle = grad;
      ctx.lineWidth = 2;
      ctx.lineCap = "round";
      ctx.stroke();
      ctx.restore();
    }

    function draw() {
      ctx.clearRect(0, 0, width, height);
      drawPerimeter();
      for (const m of markers) drawMarker(m);
    }

    // ── Update ─────────────────────────────────────────────────────────────

    function update(now: number, dtSec: number) {
      const speed = BASE_SPEED * (1 + SPEED_WOBBLE * Math.sin(now * CYCLE_FREQ));
      for (const m of markers) {
        m.s = ((m.s + speed * dtSec) % total + total) % total;
      }
    }

    let resizeTimeout: ReturnType<typeof setTimeout> | null = null;
    function scheduleResize() {
      if (resizeTimeout !== null) clearTimeout(resizeTimeout);
      resizeTimeout = setTimeout(() => {
        resizeTimeout = null;
        resize();
        draw();
      }, 200);
    }

    function onWindowResize() {
      scheduleResize();
    }

    resize();
    draw();
    window.addEventListener("resize", onWindowResize);
    const parent = canvas.parentElement;
    const resizeObserver = typeof ResizeObserver === "undefined" || !parent
      ? null
      : new ResizeObserver(scheduleResize);
    if (parent) resizeObserver?.observe(parent);
    const stopLoop = reduceMotion
      ? () => {}
      : startFrameLoop((timestamp, deltaSeconds) => {
        update(timestamp, deltaSeconds);
        draw();
      }, { fps: PERIMETER_FPS, idleFps: PERIMETER_IDLE_FPS });

    return () => {
      stopLoop();
      if (resizeTimeout !== null) clearTimeout(resizeTimeout);
      resizeObserver?.disconnect();
      window.removeEventListener("resize", onWindowResize);
    };
  }, [edge, tone, theme]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden
      className="absolute inset-0 pointer-events-none"
    />
  );
}
