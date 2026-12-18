"use client";

import { useCallback, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import type { PaymentProvider } from "@/lib/api";
import { paymentCheckDelaySeconds } from "@/lib/payment-check-delay";

interface Options {
  onStatus: (status: string) => void;
}

/** One cancellable polling run; old responses cannot overwrite a newer invoice. */
export function usePaymentPolling(options: Options) {
  const router = useRouter();
  const callbacks = useRef(options);
  callbacks.current = options;
  const generation = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const request = useRef<AbortController | null>(null);
  const cancel = useCallback(() => {
    generation.current += 1;
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    request.current?.abort();
  }, []);
  useEffect(() => cancel, [cancel]);

  const poll = useCallback((provider: PaymentProvider, paymentId: number) => {
    cancel();
    const run = generation.current;
    async function check() {
      if (run !== generation.current) return;
      let seconds = 5;
      try {
        request.current = new AbortController();
        const response = await fetch(`/api/cabinet/subscription/payment/${provider}/${paymentId}/check`, {
          method: "POST", signal: request.current.signal,
        });
        const data = await response.json();
        if (run !== generation.current) return;
        if (response.ok && typeof data.status === "string") {
          callbacks.current.onStatus(data.status);
          if (["completed", "failed", "wrong_amount"].includes(data.status)) {
            if (data.status === "completed") router.refresh();
            return;
          }
        }
        seconds = paymentCheckDelaySeconds(response.status, data, response.headers.get("retry-after"));
      } catch {
        // Transient failures retain the last known payment state.
      }
      if (run === generation.current) timer.current = setTimeout(check, seconds * 1000);
    }
    void check();
  }, [cancel, router]);
  return { poll, cancel };
}
