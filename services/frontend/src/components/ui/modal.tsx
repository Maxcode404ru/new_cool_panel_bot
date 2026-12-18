"use client";

import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { ModalBackdrop, ModalPanel } from "@/components/ui/modal-motion";
import { cardVariants } from "@/components/ui/card";
import { XMarkIcon } from "@/components/ui/xmark-icon";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

// ── body scroll lock ──

let scrollLockCount = 0;
let restoreOverflow = "";

function lockBodyScroll(): () => void {
  if (scrollLockCount === 0) {
    restoreOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
  }
  scrollLockCount += 1;
  return () => {
    scrollLockCount -= 1;
    if (scrollLockCount === 0) {
      document.body.style.overflow = restoreOverflow;
    }
  };
}

interface ModalShellOptions {
  onClose: () => void;
  dismissible?: boolean;
}

interface ModalShell {
  mounted: boolean;
  panelRef: RefObject<HTMLDivElement | null>;
}

export function useModalShell({ onClose, dismissible = true }: ModalShellOptions): ModalShell {
  const [mounted, setMounted] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => setMounted(true), []);

  useEffect(() => {
    if (!mounted) return;
    return lockBodyScroll();
  }, [mounted]);

  useEffect(() => {
    if (!mounted) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const panel = panelRef.current;
    if (!panel) return;

    const focusable = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
      (element) => element.offsetParent !== null
    );
    (focusable[0] ?? panel).focus({ preventScroll: true });

    return () => {
      if (previous?.isConnected) previous.focus({ preventScroll: true });
    };
  }, [mounted]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (dismissible) onClose();
        return;
      }

      if (event.key !== "Tab") return;
      const panel = panelRef.current;
      if (!panel) return;

      const focusable = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (element) => element.offsetParent !== null
      );
      if (focusable.length === 0) return;

      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;

      if (event.shiftKey && (active === first || !panel.contains(active))) {
        event.preventDefault();
        last.focus();
        return;
      }
      if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, dismissible]);

  return { mounted, panelRef };
}

// ── standard card-panel modal ──

export type ModalWidth = "xs" | "sm" | "md" | "lg";

const MODAL_WIDTH: Record<ModalWidth, string> = {
  xs: "max-w-xs",
  sm: "max-w-sm",
  md: "max-w-md",
  lg: "max-w-lg",
};

interface ModalProps {
  onClose: () => void;
  closeLabel: string;
  children: ReactNode;
  width?: ModalWidth;
  dismissible?: boolean;
  showCloseButton?: boolean;
  panelClassName?: string;
  labelledBy?: string;
  describedBy?: string;
}

export function Modal({
  onClose,
  closeLabel,
  children,
  width = "sm",
  dismissible = true,
  showCloseButton = true,
  panelClassName,
  labelledBy,
  describedBy,
}: ModalProps) {
  const { mounted, panelRef } = useModalShell({ onClose, dismissible });

  if (!mounted) return null;

  return createPortal(
    <ModalBackdrop
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 px-4"
      onClick={dismissible ? onClose : undefined}
      role="dialog"
      aria-modal="true"
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
    >
      <ModalPanel
        ref={panelRef}
        tabIndex={-1}
        className={cardVariants({ className: `relative w-full ${MODAL_WIDTH[width]} ${panelClassName ?? ""}`.trim() })}
        onClick={(event) => event.stopPropagation()}
      >
        {showCloseButton && (
          <button
            type="button"
            onClick={onClose}
            disabled={!dismissible}
            aria-label={closeLabel}
            className="absolute right-3 top-3 flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50"
          >
            <XMarkIcon />
          </button>
        )}
        {children}
      </ModalPanel>
    </ModalBackdrop>,
    document.body
  );
}
