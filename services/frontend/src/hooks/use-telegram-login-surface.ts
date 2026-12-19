"use client";

import { useEffect, useState } from "react";
import {
  resolveTelegramLoginSurface,
  type TelegramLoginSurfaceState,
} from "@/lib/telegram-login";

const PROBE_URL = "https://oauth.telegram.org/auth";
const PROBE_TIMEOUT_MS = 2_500;

async function probeTelegramReachable(): Promise<boolean> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
    await fetch(PROBE_URL, { mode: "no-cors", cache: "no-store", signal: controller.signal });
    clearTimeout(timer);
    return true;
  } catch {
    return false;
  }
}

export function useTelegramLoginSurface(available: boolean | null): TelegramLoginSurfaceState {
  const [reachable, setReachable] = useState<boolean | null>(null);

  useEffect(() => {
    if (available !== true) {
      setReachable(null);
      return;
    }

    let cancelled = false;
    setReachable(null);
    probeTelegramReachable().then((ok) => {
      if (!cancelled) setReachable(ok);
    });
    return () => {
      cancelled = true;
    };
  }, [available]);

  return resolveTelegramLoginSurface(available, reachable);
}
