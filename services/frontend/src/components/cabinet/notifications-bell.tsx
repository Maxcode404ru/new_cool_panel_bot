"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { X } from "lucide-react";
import { animate, type JSAnimation } from "animejs";
import { cn } from "@/lib/utils";
import { ASSETS } from "@/lib/assets";
import { formatDateTime } from "@/lib/format";
import { useEventSource } from "@/hooks/use-event-source";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";
import { IconsaxCopy } from "@/components/ui/iconsax-link-icons";
import { buttonVariants } from "@/components/ui/button-variants";
import { MenuPresence, MenuReveal } from "@/components/ui/modal-motion";
import { extractGiftCode, isBalanceRefundNotification, isGiftNotification } from "@/lib/gift";
import { notificationText } from "@/lib/notification-display";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetNotification } from "@/lib/api";

const BELL_ACTIVE = ASSETS.bellActive;
const BELL_MUTED = ASSETS.bellMuted;

interface NotificationsBellProps {
  t: Translations["notifications"];
  lang: Locale;
  initialMuted: boolean;
}


function GiftCodeCopy({
  code,
  copied,
  copyLabel,
  copiedLabel,
  onCopy,
}: {
  code: string;
  copied: boolean;
  copyLabel: string;
  copiedLabel: string;
  onCopy: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onCopy}
      title={code}
      className={buttonVariants({
        variant: "secondary",
        size: "xs",
        className: copied
          ? "copy-outline mt-2 border-transparent text-foreground"
          : "mt-2",
      })}
    >
      {copied && <CopyOutline />}
      <IconsaxCopy size={14} />
      {copied ? copiedLabel : copyLabel}
    </button>
  );
}

const TOAST_DURATION_MS = 5000;

// Scales instead of resizing: no layout on every frame of the countdown.
function ToastCountdownBar({ paused }: { paused: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const animationRef = useRef<JSAnimation | null>(null);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    const animation = animate(element, { scaleX: [1, 0], duration: TOAST_DURATION_MS, ease: "linear" });
    animationRef.current = animation;
    return () => {
      animation.cancel();
      animationRef.current = null;
    };
  }, []);

  useEffect(() => {
    const animation = animationRef.current;
    if (!animation) return;
    if (paused) animation.pause();
    else animation.play();
  }, [paused]);

  return <div ref={ref} className="h-full origin-left bg-accent-bright" />;
}

export function NotificationsBell({ t, lang, initialMuted }: NotificationsBellProps) {
  const router = useRouter();
  const containerRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [muted, setMuted] = useState(initialMuted);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(false);
  const [items, setItems] = useState<CabinetNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [clearing, setClearing] = useState(false);
  const [clearError, setClearError] = useState(false);
  const [toast, setToast] = useState<CabinetNotification | null>(null);
  const [toastPaused, setToastPaused] = useState(false);
  const { copied, showCopied } = useCopyFeedback<string>();
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const toastRemainingRef = useRef(TOAST_DURATION_MS);
  const toastStartedAtRef = useRef(0);

  function clearToastTimer() {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
      toastTimerRef.current = null;
    }
  }

  function startToastTimer(ms: number) {
    clearToastTimer();
    toastStartedAtRef.current = Date.now();
    toastTimerRef.current = setTimeout(() => setToast(null), ms);
  }

  function pauseToast() {
    if (!toastTimerRef.current) return;
    toastRemainingRef.current -= Date.now() - toastStartedAtRef.current;
    clearToastTimer();
    setToastPaused(true);
  }

  function resumeToast() {
    if (!toastPaused) return;
    setToastPaused(false);
    startToastTimer(Math.max(toastRemainingRef.current, 0));
  }

  function dismissToast() {
    clearToastTimer();
    setToast(null);
  }

  useEffect(() => {
    if (!toast) return;
    toastRemainingRef.current = TOAST_DURATION_MS;
    setToastPaused(false);
    startToastTimer(TOAST_DURATION_MS);
    return () => clearToastTimer();
  }, [toast]);

  function loadNotifications() {
    fetch("/api/cabinet/notifications")
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { items: CabinetNotification[]; unread_count: number } | null) => {
        if (!data) return;
        const items = data.items.filter((item) => item.type !== "community_discount");
        const hiddenUnreadCount = data.items.filter(
          (item) => item.type === "community_discount" && !item.read
        ).length;
        setItems(items);
        setUnreadCount(Math.max(0, data.unread_count - hiddenUnreadCount));
      })
      .catch(() => {
        // Endpoint may not exist yet — leave the bell in its current empty state.
      });
  }

  useEffect(() => {
    loadNotifications();
  }, []);

  useEventSource("/api/cabinet/notifications/stream", {
    connected: () => loadNotifications(),
    notification: (data) => {
      const notification = data as unknown as CabinetNotification;
      if (notification.type === "community_discount") {
        loadNotifications();
        return;
      }
      setItems((prev) => (prev.some((n) => n.id === notification.id) ? prev : [notification, ...prev]));
      loadNotifications();
      if (!muted && !open) setToast(notification);
    },
  });

  function markAllRead() {
    setItems((prev) => prev.map((n) => ({ ...n, read: true })));
    setUnreadCount(0);
    fetch("/api/cabinet/notifications/read-all", { method: "POST" }).catch(() => {
      // Best-effort — the local optimistic state already reflects "read".
    });
  }

  async function clearAll() {
    setClearing(true);
    setClearError(false);
    try {
      const res = await fetch("/api/cabinet/notifications", { method: "DELETE" });
      if (!res.ok) throw new Error("clear failed");
      setItems([]);
      setUnreadCount(0);
      dismissToast();
    } catch {
      setClearError(true);
    } finally {
      setClearing(false);
    }
  }

  async function toggleMuted() {
    const next = !muted;
    setPending(true);
    setError(false);
    try {
      const res = await fetch("/api/cabinet/notifications", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notifications_muted: next }),
      });
      if (!res.ok) throw new Error("update failed");
      setMuted(next);
    } catch {
      setError(true);
    } finally {
      setPending(false);
    }
  }

  function handleOpen() {
    const next = !open;
    setOpen(next);
    if (next) dismissToast();
    if (next && unreadCount > 0) {
      markAllRead();
    }
  }

  useEffect(() => {
    if (!open) return;
    function handleClickOutside(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [open]);

  function handleToastClose() {
    if (unreadCount > 0) markAllRead();
    dismissToast();
  }

  function handleItemClick(notification: CabinetNotification) {
    setOpen(false);
    if (unreadCount > 0) markAllRead();
    dismissToast();
    if (notification.type === "ticket_reply" && notification.ticket_id !== null) {
      router.push(`/support?ticket=${notification.ticket_id}`);
    } else if (notification.type === "privilege_changed") {
      router.push("/profile");
    } else if (notification.type === "broadcast" && notification.broadcast_id !== null) {
      router.push(`/news/${notification.broadcast_id}`);
    } else if (isGiftNotification(notification.type) || isBalanceRefundNotification(notification.type)) {
      router.push("/balance");
    }
  }

  async function copyGiftCode(notification: CabinetNotification) {
    const code = extractGiftCode(notification.message);
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
    } catch {
      return;
    }
    showCopied(String(notification.id));
  }

  const toastGiftCode = toast ? extractGiftCode(toast.message) : null;

  return (
    <div className="relative" ref={containerRef}>
      <button
        type="button"
        aria-label={t.heading}
        onClick={handleOpen}
        className="relative w-9 h-9 flex items-center justify-center hover:opacity-75 active:opacity-60 transition-opacity duration-150"
      >
        <img src={muted ? BELL_MUTED : BELL_ACTIVE} alt="" width={22} height={22} className="theme-adaptive-icon" />
        {unreadCount > 0 && (
          <span
            className={cn(
              "absolute top-1.5 right-1.5 w-2 h-2 rounded-full border border-background",
              muted ? "bg-muted-foreground" : "bg-accent-bright"
            )}
          />
        )}
      </button>

      <MenuPresence>
        {toast && (
          <MenuReveal
            key={toast.id}
            role="status"
            onMouseEnter={pauseToast}
            onMouseLeave={resumeToast}
            className="fixed left-4 right-4 top-[4.5rem] z-50 w-auto max-w-none overflow-hidden rounded-xl border border-border bg-background shadow-lg shadow-black/40 lg:absolute lg:left-auto lg:right-0 lg:top-full lg:mt-2 lg:w-72 lg:max-w-[calc(100vw-2rem)]"
          >
            <button
              type="button"
              aria-label={t.toast_close}
              onClick={handleToastClose}
              className="absolute top-2 right-2 w-5 h-5 flex items-center justify-center text-muted-foreground hover:text-foreground transition-colors"
            >
              <X size={14} />
            </button>
            <div className="pl-4 pr-8 pt-3.5 pb-3">
              <button
                type="button"
                onClick={() => handleItemClick(toast)}
                className="w-full text-left"
              >
                <div className="text-sm font-semibold text-foreground mb-1">{t.toast_title}</div>
                <div className="text-xs text-muted-foreground">
                  {notificationText(t, toast)}
                  {toast.ticket_id !== null && <> #{toast.ticket_id}</>}
                </div>
              </button>
              {toastGiftCode && (
                <GiftCodeCopy
                  code={toastGiftCode}
                  copied={copied === String(toast.id)}
                  copyLabel={t.copy_code}
                  copiedLabel={t.code_copied}
                  onCopy={() => void copyGiftCode(toast)}
                />
              )}
            </div>
            <div className="h-[3px] bg-muted">
              <ToastCountdownBar paused={toastPaused} />
            </div>
          </MenuReveal>
        )}
      </MenuPresence>

      <MenuPresence>
        {open && (
          <MenuReveal className="fixed left-4 right-4 top-[4.5rem] z-50 w-auto max-w-none rounded-xl border border-border bg-background p-4 shadow-lg shadow-black/40 lg:absolute lg:left-auto lg:right-0 lg:top-full lg:mt-2 lg:w-72 lg:max-w-[calc(100vw-2rem)]">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold">{t.heading}</h2>
            {items.length > 0 && (
              <button
                type="button"
                onClick={clearAll}
                disabled={clearing}
                className="text-xs text-muted-foreground hover:text-accent-bright transition-colors disabled:opacity-50"
              >
                {t.clear_action}
              </button>
            )}
          </div>
          {clearError && <p className="mb-3 text-xs text-accent-bright">{t.clear_error}</p>}

          {items.length === 0 ? (
            <p className="text-xs text-muted-foreground mb-4">{t.empty}</p>
          ) : (
            <ul className="space-y-1 mb-4 max-h-64 overflow-y-auto">
              {items.map((notification) => {
                const giftCode = extractGiftCode(notification.message);
                return (
                  <li key={notification.id}>
                    <div className="rounded-lg px-2.5 py-2 hover:bg-muted transition-colors">
                      <button
                        type="button"
                        onClick={() => handleItemClick(notification)}
                        className="w-full text-left"
                      >
                        <div className="text-xs text-foreground">
                          {notificationText(t, notification)}
                          {notification.ticket_id !== null && <> #{notification.ticket_id}</>}
                        </div>
                        <div className="text-[11px] text-muted-foreground mt-0.5">{formatDateTime(notification.created_at, lang)}</div>
                      </button>
                      {giftCode && (
                        <GiftCodeCopy
                          code={giftCode}
                          copied={copied === String(notification.id)}
                          copyLabel={t.copy_code}
                          copiedLabel={t.code_copied}
                          onCopy={() => void copyGiftCode(notification)}
                        />
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          <div className="border-t border-border pt-3">
            <div className="flex items-center gap-2 mb-2 text-xs text-muted-foreground">
              <img src={muted ? BELL_MUTED : BELL_ACTIVE} alt="" width={16} height={16} className="theme-adaptive-icon" />
              {muted ? t.muted_status : t.active_status}
            </div>
            <button
              type="button"
              onClick={toggleMuted}
              disabled={pending}
              className={cn(
                "w-full text-left text-sm px-3 py-2 rounded-lg border border-border hover:bg-muted transition-colors disabled:opacity-50",
                muted ? "text-foreground" : "text-muted-foreground"
              )}
            >
              {t.mute_action}
            </button>
            {error && <p className="mt-2 text-xs text-accent-bright">{t.error}</p>}
          </div>
          </MenuReveal>
        )}
      </MenuPresence>
    </div>
  );
}
