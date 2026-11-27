"use client";

import { useEffect, useState } from "react";
import { AccessPerimeter } from "@/components/background/access-perimeter";
import { nativeConnectionClientName, safeNativeConnectionLink } from "@/lib/connection-guide";
import { buttonVariants } from "@/components/ui/button-variants";

interface NativeConnectionRedirectProps {
  openingLabel: string;
  invalidLabel: string;
  fallbackLabel: string;
  clientFallbackLabel: string;
}

export function NativeConnectionRedirect({
  openingLabel,
  invalidLabel,
  fallbackLabel,
  clientFallbackLabel,
}: NativeConnectionRedirectProps) {
  const [target, setTarget] = useState<string | null>(null);
  const [clientName, setClientName] = useState<string | null>(null);
  const [invalid, setInvalid] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const rawTarget = params.get("url");
    const rawClientName = params.get("client");
    const safeTarget = safeNativeConnectionLink(rawTarget);
    if (!safeTarget) {
      setInvalid(true);
      return;
    }

    setTarget(safeTarget);
    setClientName(rawClientName || nativeConnectionClientName(safeTarget));
    window.location.replace(safeTarget);
  }, []);

  const displayClientName = clientName || (target && nativeConnectionClientName(target)) || clientFallbackLabel;
  const openingText = openingLabel.replace("{client}", displayClientName);
  const fallbackText = fallbackLabel.replace("{client}", displayClientName);

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-6">
      <section className="relative z-10 w-full max-w-md overflow-hidden rounded-xl border-0 bg-background/80 p-6 text-center shadow-2xl backdrop-blur-md">
        <AccessPerimeter edge />
        <div className="relative z-10">
          <p className="break-words text-sm text-muted-foreground">{invalid ? invalidLabel : openingText}</p>
          {target && (
            <div className="mt-4 flex w-full justify-center">
              <a
                href={target}
                className={buttonVariants({
                  variant: "secondary",
                  size: "sm",
                  className: "w-full max-w-full whitespace-normal break-words text-center sm:w-auto",
                })}
              >
                {fallbackText}
              </a>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}
