"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

/** Duration of the one-shot `CopyOutline` ring animation. */
export const COPY_FEEDBACK_MS = 2000;

/**
 * Copy confirmation state for buttons that render `.copy-outline` and
 * `<CopyOutline />` while `copied` is set. Pass a key to tell several copy buttons apart.
 *
 * A repeated copy restarts the outline: the ring unmounts synchronously,
 * the browser renders one frame without it, and only then is it re-added.
 * Earlier timers never cut a newer confirmation short and are cleared on
 * unmount.
 */
export function useCopyFeedback<K extends string = "copied">() {
  const [copied, setCopied] = useState<K | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const frame = useRef<number | null>(null);

  const clearPending = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    timer.current = null;
    frame.current = null;
  }, []);

  useEffect(() => clearPending, [clearPending]);

  const showCopied = useCallback(
    (key?: K) => {
      clearPending();
      flushSync(() => setCopied(null));
      frame.current = requestAnimationFrame(() => {
        frame.current = requestAnimationFrame(() => {
          frame.current = null;
          setCopied(key ?? ("copied" as K));
          timer.current = setTimeout(() => {
            timer.current = null;
            setCopied(null);
          }, COPY_FEEDBACK_MS);
        });
      });
    },
    [clearPending]
  );

  const resetCopied = useCallback(() => {
    clearPending();
    setCopied(null);
  }, [clearPending]);

  return { copied, showCopied, resetCopied };
}
