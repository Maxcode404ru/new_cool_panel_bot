"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { cn } from "@/lib/utils";
import { ROUTE_PROGRESS_SAFETY_MS, shouldStartRouteProgress } from "@/lib/route-progress";

const TRICKLE_CAP = 90;
const TRICKLE_INTERVAL_MS = 220;
const MIN_VISIBLE_MS = 220;
const COMPLETE_HOLD_MS = 200;
const FADE_MS = 200;

function RouteProgressBar() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const currentKey = `${pathname}?${searchParams.toString()}`;
  const prevKey = useRef(currentKey);

  const [progress, setProgress] = useState(0);
  const [visible, setVisible] = useState(false);

  const startedAt = useRef<number | null>(null);
  const trickleInterval = useRef<ReturnType<typeof setInterval> | null>(null);
  const finishTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);
  const resetTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);
  const safetyTimeout = useRef<ReturnType<typeof setTimeout> | null>(null);

  function clearTimers() {
    if (trickleInterval.current) clearInterval(trickleInterval.current);
    if (finishTimeout.current) clearTimeout(finishTimeout.current);
    if (resetTimeout.current) clearTimeout(resetTimeout.current);
    if (safetyTimeout.current) clearTimeout(safetyTimeout.current);
    trickleInterval.current = null;
    finishTimeout.current = null;
    resetTimeout.current = null;
    safetyTimeout.current = null;
  }

  function start() {
    clearTimers();
    startedAt.current = Date.now();
    setVisible(true);
    setProgress(0);
    requestAnimationFrame(() => requestAnimationFrame(() => setProgress(15)));
    trickleInterval.current = setInterval(() => {
      setProgress((p) => (p >= TRICKLE_CAP ? p : p + Math.max(1, (TRICKLE_CAP - p) * 0.15)));
    }, TRICKLE_INTERVAL_MS);
    // A cancelled or failed navigation never changes the route key.
    safetyTimeout.current = setTimeout(finish, ROUTE_PROGRESS_SAFETY_MS);
  }

  function finish() {
    const elapsed = startedAt.current ? Date.now() - startedAt.current : MIN_VISIBLE_MS;
    const wait = Math.max(MIN_VISIBLE_MS - elapsed, 0);
    startedAt.current = null;
    if (safetyTimeout.current) {
      clearTimeout(safetyTimeout.current);
      safetyTimeout.current = null;
    }
    finishTimeout.current = setTimeout(() => {
      if (trickleInterval.current) {
        clearInterval(trickleInterval.current);
        trickleInterval.current = null;
      }
      setProgress(100);
      resetTimeout.current = setTimeout(() => {
        setVisible(false);
        resetTimeout.current = setTimeout(() => setProgress(0), FADE_MS);
      }, COMPLETE_HOLD_MS);
    }, wait);
  }

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const anchor = (e.target as HTMLElement)?.closest?.("a");
      if (!anchor) return;
      if (anchor.target === "_blank" || anchor.hasAttribute("download")) return;
      // Next Link calls preventDefault() for normal client navigation too;
      // only explicitly non-navigational anchors opt out of the loader.
      if (anchor.hasAttribute("data-no-route-progress")) return;
      if (!shouldStartRouteProgress(anchor.getAttribute("href"), window.location.href)) return;
      start();
    }
    document.addEventListener("click", handleClick);
    return () => document.removeEventListener("click", handleClick);
  }, []);

  useEffect(() => {
    if (currentKey === prevKey.current) return;
    prevKey.current = currentKey;
    finish();
  }, [currentKey]);

  useEffect(() => clearTimers, []);

  return (
    <div
      aria-hidden
      className={cn(
        "fixed top-0 left-0 z-[60] h-[2px] pointer-events-none transition-[width,opacity] ease-out",
        progress === 0 ? "duration-0" : "duration-200",
        visible ? "opacity-100" : "opacity-0"
      )}
      style={{ width: `${progress}%` }}
    >
      <div className="h-full w-full bg-[linear-gradient(90deg,var(--route-progress-start),var(--route-progress-end))] shadow-[0_0_6px_1px_var(--route-progress-glow)]" />
    </div>
  );
}

export function RouteProgress() {
  return (
    <Suspense fallback={null}>
      <RouteProgressBar />
    </Suspense>
  );
}
