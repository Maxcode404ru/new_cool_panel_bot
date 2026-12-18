"use client";

import Link from "next/link";
import { GlassPlate } from "@/components/ui/glass-plate";
import { WipSignalRings } from "@/components/background/wip-signal-rings";
import { BalancedDividerLabel } from "@/components/ui/balanced-divider-label";
import { buttonVariants } from "@/components/ui/button";
import { FadeIn } from "@/components/ui/fade-in";
import { ASSETS } from "@/lib/assets";
import type { Translations } from "@/lib/i18n";

interface PlaceholderPageProps {
  title: string;
  t: Translations["placeholder"];
  note?: string;
}

export function PlaceholderPage({ title, t, note }: PlaceholderPageProps) {
  return (
    <div className="relative flex flex-col items-center justify-center text-center px-6 py-20 overflow-hidden">

      <WipSignalRings />

      <div className="relative z-10 max-w-lg mx-auto">

        <FadeIn custom={0} className="mb-4">
          <BalancedDividerLabel
            left={t.status_label_left}
            right={t.status_label_right}
            className="text-xs font-medium uppercase tracking-[0.3em] text-accent-bright/70"
          />
        </FadeIn>

        <FadeIn custom={0.1} className="flex items-center justify-center mb-6">
          <div className="relative isolate p-3 rounded-2xl glass-blur-sm">
            <GlassPlate className="absolute inset-0 -z-10 h-full w-full rounded-2xl" />
            <img src={ASSETS.wipBadge} alt="" width={32} height={32} className="theme-adaptive-icon" />
          </div>
        </FadeIn>

        <FadeIn as="h1" custom={0.2} className="text-2xl font-bold tracking-tight mb-2">
          {title}
        </FadeIn>

        <FadeIn as="p" custom={0.3} className="text-sm text-muted-foreground max-w-sm mb-2">
          {t.description}
        </FadeIn>

        {note ? (
          <FadeIn as="p" custom={0.35} className="text-xs text-muted-foreground/70 max-w-sm mb-6">
            {note}
          </FadeIn>
        ) : (
          <div className="mb-6" />
        )}

        <FadeIn custom={0.4}>
          <Link href="/dashboard" className={buttonVariants({ variant: "secondary" })}>
            {t.back_button}
          </Link>
        </FadeIn>

      </div>
    </div>
  );
}
