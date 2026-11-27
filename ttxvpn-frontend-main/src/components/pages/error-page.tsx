"use client";

import { Button, buttonVariants } from "@/components/ui/button";
import { StatusPageShell } from "@/components/pages/status-page-shell";
import type { Translations } from "@/lib/i18n";

interface ErrorPageProps {
  t: Translations["error"];
  onRetry: () => void;
}

export function ErrorPage({ t, onRetry }: ErrorPageProps) {
  return (
    <StatusPageShell
      glowClassName="w-[600px] h-[400px] opacity-[0.06] blur-[140px]"
      heading={t.heading}
      description={t.description}
      actions={
        <div className="flex flex-col sm:flex-row items-center justify-center gap-3">
          <Button size="lg" onClick={onRetry}>
            {t.retry_button}
          </Button>
          <a href="/dashboard" className={buttonVariants({ variant: "secondary", size: "lg" })}>
            {t.home_button}
          </a>
        </div>
      }
    />
  );
}
