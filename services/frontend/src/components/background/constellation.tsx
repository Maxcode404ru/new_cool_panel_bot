"use client";

import { useEffect, useRef } from "react";
import { fitCanvasToViewport } from "@/lib/canvas-scene";
import { startFrameLoop } from "@/lib/frame-loop";
import {
  CONSTELLATION_FPS,
  CONSTELLATION_GROUP_LINK_DISTANCE,
  CONSTELLATION_IDLE_FPS,
  CONSTELLATION_MAX_LINK_DISTANCE,
  constellationGroupCount,
  constellationLinkOpacity,
  constellationNodeCount,
} from "@/lib/constellation";
import type { ResolvedSiteTheme } from "@/hooks/use-site-theme";

interface Node {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  alpha: number;
  group: number;
}

const WRAP_MARGIN = 24;

function makeNode(width: number, height: number, group: number, x?: number, y?: number): Node {
  return {
    x: x ?? Math.random() * width,
    y: y ?? Math.random() * height,
    vx: (Math.random() - 0.5) * 4.2,
    vy: (Math.random() - 0.5) * 4.2,
    radius: Math.random() * 0.9 + 0.7,
    alpha: Math.random() * 0.28 + 0.32,
    group,
  };
}

function buildNodes(width: number, height: number): Node[] {
  const target = constellationNodeCount(width, height);
  const groups = constellationGroupCount(target);
  const nodes: Node[] = [];

  for (let group = 0; group < groups; group++) {
    const centerX = Math.random() * width;
    const centerY = Math.random() * height;
    const groupSize = 3 + Math.floor(Math.random() * 5);
    const spread = 28 + Math.random() * 78;
    for (let index = 0; index < groupSize && nodes.length < target; index++) {
      const angle = Math.random() * Math.PI * 2;
      const distance = Math.random() * spread;
      nodes.push(makeNode(
        width,
        height,
        group,
        centerX + Math.cos(angle) * distance,
        centerY + Math.sin(angle) * distance,
      ));
    }
  }

  while (nodes.length < target) {
    nodes.push(makeNode(width, height, -1 - nodes.length));
  }
  return nodes;
}

/**
 * A sparse, slowly drifting constellation. It is deliberately quieter than the
 * starfield: short intra-cluster links, faint long links and no glow.
 */
export function Constellation({ theme }: { theme: ResolvedSiteTheme }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    if (!canvasRef.current) return;
    const canvas: HTMLCanvasElement = canvasRef.current;
    const maybeCtx = canvas.getContext("2d");
    if (!maybeCtx) return;
    const ctx: CanvasRenderingContext2D = maybeCtx;
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const ink = theme === "light" ? "0, 0, 0" : "255, 255, 255";
    const lineScale = theme === "light" ? 0.82 : 1;

    let width = 0;
    let height = 0;
    let nodes: Node[] = [];

    function resize() {
      const size = fitCanvasToViewport(canvas, ctx);
      width = size.width;
      height = size.height;
      nodes = buildNodes(width, height);
    }

    function update(deltaSeconds: number) {
      for (const node of nodes) {
        node.x += node.vx * deltaSeconds;
        node.y += node.vy * deltaSeconds;
        if (node.x < -WRAP_MARGIN) node.x = width + WRAP_MARGIN;
        if (node.x > width + WRAP_MARGIN) node.x = -WRAP_MARGIN;
        if (node.y < -WRAP_MARGIN) node.y = height + WRAP_MARGIN;
        if (node.y > height + WRAP_MARGIN) node.y = -WRAP_MARGIN;
      }
    }

    function draw(timestamp: number) {
      ctx.clearRect(0, 0, width, height);
      const pulse = 0.9 + Math.sin((timestamp / 1000) * 0.22) * 0.1;

      ctx.lineWidth = 0.6;
      for (let first = 0; first < nodes.length; first++) {
        const a = nodes[first];
        for (let second = first + 1; second < nodes.length; second++) {
          const b = nodes[second];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const sameGroup = a.group === b.group && a.group >= 0;
          if (Math.abs(dx) > CONSTELLATION_MAX_LINK_DISTANCE || Math.abs(dy) > CONSTELLATION_MAX_LINK_DISTANCE) {
            continue;
          }
          const distance = Math.hypot(dx, dy);
          const limit = sameGroup ? CONSTELLATION_GROUP_LINK_DISTANCE : CONSTELLATION_MAX_LINK_DISTANCE;
          if (distance >= limit) continue;
          const opacity = constellationLinkOpacity(distance, sameGroup) * pulse * lineScale;
          if (opacity < 0.004) continue;
          ctx.strokeStyle = `rgba(${ink}, ${opacity})`;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }
      }

      for (const node of nodes) {
        ctx.fillStyle = `rgba(${ink}, ${node.alpha * pulse * lineScale})`;
        ctx.beginPath();
        ctx.arc(node.x, node.y, node.radius, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    let resizeTimeout: ReturnType<typeof setTimeout>;
    function onResize() {
      clearTimeout(resizeTimeout);
      resizeTimeout = setTimeout(() => {
        resize();
        if (reduceMotion) draw(0);
      }, 200);
    }

    resize();
    window.addEventListener("resize", onResize);

    let stopLoop = () => {};
    if (reduceMotion) {
      draw(0);
    } else {
      stopLoop = startFrameLoop((timestamp, deltaSeconds) => {
        update(deltaSeconds);
        draw(timestamp);
      }, { fps: CONSTELLATION_FPS, idleFps: CONSTELLATION_IDLE_FPS });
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
