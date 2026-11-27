"use client";

import { useEffect, useRef } from "react";

type EventHandlers = Record<string, (data: Record<string, unknown>) => void>;

export function useEventSource(url: string | null, handlers: EventHandlers) {
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  useEffect(() => {
    if (!url) return;
    const eventSourceUrl = url;

    let closed = false;
    let retryAttempt = 0;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let cleanupCurrent: (() => void) | null = null;

    function scheduleReconnect() {
      if (closed || retryTimer) return;
      const delay = Math.min(10_000, 1_000 * 2 ** Math.min(retryAttempt, 3));
      retryAttempt += 1;
      retryTimer = setTimeout(() => {
        retryTimer = null;
        connect();
      }, delay);
    }

    function connect() {
      if (closed) return;

      const es = new EventSource(eventSourceUrl);
      const onOpen = () => {
        retryAttempt = 0;
      };
      const onError = () => {
        cleanupCurrent?.();
        cleanupCurrent = null;
        scheduleReconnect();
      };

      es.addEventListener("open", onOpen);
      es.addEventListener("error", onError);

      const eventNames = Object.keys(handlersRef.current);
      const listeners = eventNames.map((name): [string, EventListener] => {
        const listener: EventListener = (event) => {
          const messageEvent = event as MessageEvent<string>;
          try {
            const data = messageEvent.data ? JSON.parse(messageEvent.data) : {};
            handlersRef.current[name]?.(data);
          } catch {
            // Malformed payload — ignore this event, keep the connection.
          }
        };
        es.addEventListener(name, listener);
        return [name, listener];
      });

      cleanupCurrent = () => {
        es.removeEventListener("open", onOpen);
        es.removeEventListener("error", onError);
        for (const [name, listener] of listeners) es.removeEventListener(name, listener);
        es.close();
      };
    }

    connect();

    return () => {
      closed = true;
      if (retryTimer) clearTimeout(retryTimer);
      retryTimer = null;
      cleanupCurrent?.();
      cleanupCurrent = null;
    };
  }, [url]);
}
