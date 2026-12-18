"use client";

import { useEffect, useRef, useState } from "react";

// Single reusable primitive for the 503 experience's mandatory 10s recovery
// loop. See docs/frontend/design-system/night-flight.md.

const CHECK_INTERVAL_MS = 10_000;
const REQUEST_TIMEOUT_MS = 4_000;

export type BackendStatus = "checking" | "unavailable" | "restored";

interface UseBackendHealthResult {
  status: BackendStatus;
  secondsToNextCheck: number;
  offline: boolean;
}

export function useBackendHealth(onRestored: () => void): UseBackendHealthResult {
  const [status, setStatus] = useState<BackendStatus>("checking");
  const [secondsToNextCheck, setSecondsToNextCheck] = useState(CHECK_INTERVAL_MS / 1000);
  const [offline, setOffline] = useState(false);

  // Ref, not a dependency — the effect below must not re-run (and restart
  // the loop) just because the caller passed a new function identity.
  const onRestoredRef = useRef(onRestored);
  onRestoredRef.current = onRestored;

  useEffect(() => {
    let cancelled = false;
    let inFlight = false;
    let probeInterval: ReturnType<typeof setInterval> | null = null;
    let countdownInterval: ReturnType<typeof setInterval> | null = null;
    let controller: AbortController | null = null;

    function stopLoop() {
      if (probeInterval) clearInterval(probeInterval);
      if (countdownInterval) clearInterval(countdownInterval);
      probeInterval = null;
      countdownInterval = null;
    }

    async function probe() {
      // One in-flight probe at a time — a slow/hung request must not stack
      // with the next scheduled tick.
      if (inFlight || cancelled) return;
      inFlight = true;

      controller = new AbortController();
      const timeoutId = setTimeout(() => controller?.abort(), REQUEST_TIMEOUT_MS);

      try {
        const res = await fetch("/api/health/ready", { cache: "no-store", signal: controller.signal });
        if (cancelled) return;
        if (res.ok) {
          let maintenanceRes: Response | null = null;
          try {
            maintenanceRes = await fetch("/api/maintenance", { cache: "no-store", signal: controller.signal });
          } catch (error) {
            if (controller.signal.aborted) throw error;
          }
          const maintenance = maintenanceRes?.ok
            ? await maintenanceRes.json().catch(() => null) as { active?: boolean } | null
            : null;
          if (maintenance?.active) {
            setStatus("unavailable");
            setSecondsToNextCheck(CHECK_INTERVAL_MS / 1000);
            return;
          }
          setStatus("restored");
          stopLoop();
          onRestoredRef.current();
        } else {
          setStatus("unavailable");
          setSecondsToNextCheck(CHECK_INTERVAL_MS / 1000);
        }
      } catch {
        if (!cancelled) {
          setStatus("unavailable");
          setSecondsToNextCheck(CHECK_INTERVAL_MS / 1000);
        }
      } finally {
        clearTimeout(timeoutId);
        inFlight = false;
      }
    }

    function updateOnlineState() {
      setOffline(!navigator.onLine);
    }

    updateOnlineState();
    window.addEventListener("online", updateOnlineState);
    window.addEventListener("offline", updateOnlineState);

    probe();
    probeInterval = setInterval(probe, CHECK_INTERVAL_MS);
    countdownInterval = setInterval(() => {
      setSecondsToNextCheck((s) => (s > 0 ? s - 1 : 0));
    }, 1000);

    return () => {
      cancelled = true;
      controller?.abort();
      stopLoop();
      window.removeEventListener("online", updateOnlineState);
      window.removeEventListener("offline", updateOnlineState);
    };
  }, []);

  return { status, secondsToNextCheck, offline };
}
