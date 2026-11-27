"use client";

import { useState } from "react";
import { createPortal } from "react-dom";
import { ModalBackdrop, ModalPanel } from "@/components/ui/modal-motion";
import { useModalShell } from "@/components/ui/modal";
import { XMarkIcon } from "@/components/ui/xmark-icon";
import { cn } from "@/lib/utils";

interface ImageLightboxProps {
  src: string;
  alt?: string;
  closeLabel: string;
  onClose: () => void;
}

export function ImageLightbox({ src, alt = "", closeLabel, onClose }: ImageLightboxProps) {
  const { mounted, panelRef } = useModalShell({ onClose });
  const [zoomed, setZoomed] = useState(false);

  if (!mounted) return null;

  return createPortal(
    <ModalBackdrop
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 p-6"
      onClick={onClose}
    >
      <button
        type="button"
        onClick={onClose}
        aria-label={closeLabel}
        className="absolute right-4 top-4 flex h-8 w-8 items-center justify-center rounded-md text-white/80 transition-colors hover:text-white"
      >
        <XMarkIcon />
      </button>
      <ModalPanel
        ref={panelRef}
        className="max-h-[calc(100vh-3rem)] max-w-[calc(100vw-2rem)] overflow-auto rounded-lg bg-background/20 p-1"
        onClick={(e) => e.stopPropagation()}
      >
        <img
          src={src}
          alt={alt}
          onClick={() => setZoomed((current) => !current)}
          onDoubleClick={() => setZoomed(true)}
          className={cn(
            "block rounded-lg object-contain",
            zoomed
              ? "max-h-none max-w-none cursor-zoom-out"
              : "max-h-[calc(100vh-4rem)] max-w-[calc(100vw-3rem)] cursor-zoom-in",
          )}
        />
      </ModalPanel>
    </ModalBackdrop>,
    document.body
  );
}
