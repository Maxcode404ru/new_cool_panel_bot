"use client";

import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { IconsaxCopy } from "@/components/ui/iconsax-link-icons";
import { buttonVariants } from "@/components/ui/button-variants";
import { Modal } from "@/components/ui/modal";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";
import { brandedQrPath, isPngContentType } from "@/lib/qr-code";

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

interface ShareOptions {
  label: string;
  title: string;
  text: string;
}

interface QrModalProps {
  url: string;
  heading: string;
  alt: string;
  closeLabel: string;
  copyLabel: string;
  copiedLabel: string;
  onClose: () => void;
  share?: ShareOptions;
}

export function QrModal({ url, heading, alt, closeLabel, copyLabel, copiedLabel, onClose, share }: QrModalProps) {
  const [dataUrl, setDataUrl] = useState<string | null>(null);
  const { copied, showCopied } = useCopyFeedback();
  const [canNativeShare, setCanNativeShare] = useState(false);

  useEffect(() => {
    setCanNativeShare(typeof navigator !== "undefined" && typeof navigator.share === "function");
  }, []);

  useEffect(() => {
    let cancelled = false;
    const path = brandedQrPath(url);

    async function loadQr() {
      if (path) {
        try {
          const response = await fetch(path, { cache: "no-store" });
          if (response.ok && isPngContentType(response.headers.get("content-type"))) {
            const dataUrl = await blobToDataUrl(await response.blob());
            if (!cancelled) setDataUrl(dataUrl);
            return;
          }
        } catch {
          // Fall through to the local generator only when the branded image
          // cannot be loaded.
        }
      }

      try {
        const fallback = await QRCode.toDataURL(url, {
          width: 256,
          margin: 1,
          color: { dark: "#000000", light: "#ffffff" },
        });
        if (!cancelled) setDataUrl(fallback);
      } catch {
        if (!cancelled) setDataUrl(null);
      }
    }

    void loadQr();
    return () => {
      cancelled = true;
    };
  }, [url]);


  async function copyUrl() {
    if (!navigator.clipboard) return;
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      return;
    }
    showCopied();
  }

  async function shareUrl() {
    if (!share) return;
    const shareData: ShareData = { title: share.title, text: share.text, url };

    if (dataUrl && navigator.canShare) {
      try {
        const blob = await (await fetch(dataUrl)).blob();
        const file = new File([blob], "qr.png", { type: "image/png" });
        if (navigator.canShare({ files: [file] })) {
          (shareData as ShareData & { files: File[] }).files = [file];
        }
      } catch {
        // Ignore — falls back to sharing without the file
      }
    }

    try {
      await navigator.share(shareData);
    } catch (err) {
      if ((err as DOMException)?.name !== "AbortError") {
        await copyUrl();
      }
    }
  }
  const showShare = share && canNativeShare && !copied;

  return (
    <Modal onClose={onClose} closeLabel={closeLabel} width="xs" panelClassName="text-center">
    <h2 className="text-base font-semibold mb-4">{heading}</h2>

    <div className="flex items-center justify-center mb-4">
      {dataUrl ? (
        <img src={dataUrl} alt={alt} width={220} height={220} className="rounded-lg" />
      ) : (
        <div className="w-[220px] h-[220px] rounded-lg bg-background/60 border border-border animate-pulse motion-reduce:animate-none" />
      )}
    </div>

    <button
      type="button"
      onClick={showShare ? shareUrl : copyUrl}
      className={buttonVariants({
        variant: "secondary",
        size: "sm",
        className: copied ? "copy-outline w-full border-transparent text-foreground" : "w-full",
      })}
    >
      {copied && <CopyOutline />}
      {!showShare && <IconsaxCopy size={16} />}
      {showShare ? share.label : copied ? copiedLabel : copyLabel}
    </button>
    </Modal>
  );
}
