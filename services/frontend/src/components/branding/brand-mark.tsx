"use client";

import { useEffect, useState } from "react";
import { brandingInitial } from "@/lib/branding-appearance";
import { cn } from "@/lib/utils";

interface BrandMarkProps {
  name: string;
  logoUrl: string | null;
  size?: number;
  maxWidth?: number;
  className?: string;
  imageClassName?: string;
}

/**
 * Project mark shared by every header and preview. An absent or failed logo is
 * represented by the first letter of the configured name inside a square frame.
 */
export function BrandMark({
  name,
  logoUrl,
  size = 28,
  maxWidth,
  className,
  imageClassName,
}: BrandMarkProps) {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [logoUrl]);

  if (logoUrl && !failed) {
    return (
      <img
        src={logoUrl}
        alt=""
        className={cn("shrink-0 object-contain", imageClassName)}
        style={{ height: size, width: "auto", maxWidth: maxWidth ?? size * 1.7 }}
        onError={() => setFailed(true)}
      />
    );
  }

  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-md border border-border bg-muted font-semibold leading-none text-foreground",
        className,
      )}
      style={{ width: size, height: size, fontSize: Math.max(11, Math.round(size * 0.45)) }}
    >
      {brandingInitial(name)}
    </span>
  );
}
