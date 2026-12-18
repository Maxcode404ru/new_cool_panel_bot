"use client";

import { useEffect, useRef, useState } from "react";
import type { SubscriptionQuote } from "@/lib/api";

interface SubscriptionQuoteOptions {
  planId: number;
  periodId: number | null;
  addonQuantity: number;
  enabled: boolean;
  isGift?: boolean;
  resolveError: (code: string | null) => string;
  onQuantityRejected: (lastAcceptedQuantity: number) => void;
}

interface SubscriptionQuoteState {
  quote: SubscriptionQuote | null;
  loading: boolean;
  initialLoading: boolean;
  error: string | null;
  retry: () => void;
}

export function useSubscriptionQuote({
  planId,
  periodId,
  addonQuantity,
  enabled,
  isGift = false,
  resolveError,
  onQuantityRejected,
}: SubscriptionQuoteOptions): SubscriptionQuoteState {
  const [quote, setQuote] = useState<SubscriptionQuote | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [initialRequestSettled, setInitialRequestSettled] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resolvedKey, setResolvedKey] = useState<string | null>(null);
  const [requestVersion, setRequestVersion] = useState(0);
  const lastAcceptedQuantityRef = useRef(0);
  const resolveErrorRef = useRef(resolveError);
  const onQuantityRejectedRef = useRef(onQuantityRejected);

  resolveErrorRef.current = resolveError;
  onQuantityRejectedRef.current = onQuantityRejected;
  const requestKey = `${planId}:${periodId ?? ""}:${addonQuantity}:${isGift ? "gift" : "self"}`;

  useEffect(() => {
    if (!enabled || periodId === null) {
      setLoading(false);
      setQuote(null);
      setError(null);
      setResolvedKey(requestKey);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setResolvedKey(null);

    fetch("/api/cabinet/subscription/quote", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ plan_id: planId, period_id: periodId, device_addon_quantity: addonQuantity, is_gift: isGift }),
    })
      .then(async (res) => {
        const data = await res.json();
        if (cancelled) return;
        setResolvedKey(requestKey);
        if (!res.ok) {
          const detail = typeof data.detail === "string" ? data.detail : null;
          setError(resolveErrorRef.current(detail));
          setQuote(null);
          if (detail === "device_limit_max_exceeded" && addonQuantity !== lastAcceptedQuantityRef.current) {
            onQuantityRejectedRef.current(lastAcceptedQuantityRef.current);
          }
          return;
        }
        setQuote(data);
        setError(null);
        lastAcceptedQuantityRef.current = addonQuantity;
      })
      .catch(() => {
        if (cancelled) return;
        setResolvedKey(requestKey);
        setError(resolveErrorRef.current(null));
        setQuote(null);
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
          setInitialRequestSettled(true);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [planId, periodId, addonQuantity, enabled, isGift, requestVersion]);

  function retry() {
    setLoading(true);
    setQuote(null);
    setError(null);
    setResolvedKey(null);
    setRequestVersion((current) => current + 1);
  }

  const hasCurrentQuote = resolvedKey === requestKey;
  const quoteIsLoading = enabled && periodId !== null && (loading || !hasCurrentQuote);
  return {
    // Keep the last successful quote visible while a replacement is loading.
    // Consumers animate its values to the newly resolved quote instead of
    // removing the price rows during every period or quantity change.
    quote: hasCurrentQuote ? quote : quoteIsLoading ? quote : null,
    loading: quoteIsLoading,
    initialLoading: enabled && periodId !== null && loading && !initialRequestSettled,
    error: hasCurrentQuote ? error : null,
    retry,
  };
}
