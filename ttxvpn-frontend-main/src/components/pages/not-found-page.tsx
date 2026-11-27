"use client";

import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { NotFoundGlyphField } from "@/components/background/not-found-glyph-field";
import { StatusPageShell } from "@/components/pages/status-page-shell";
import type { Translations } from "@/lib/i18n";

interface NotFoundPageProps {
  t: Translations["not_found"];
}

export function NotFoundPage({ t }: NotFoundPageProps) {
  return (
    <StatusPageShell
      background={<NotFoundGlyphField />}
      glowClassName="top-[55%] w-[900px] h-[520px] opacity-[0.07] blur-[150px]"
      label={{ left: t.route_label_left, right: t.route_label_right }}
      code={t.code}
      heading={t.heading}
      description={t.description}
      actions={
          <Link href="/dashboard" className={buttonVariants({ variant: "secondary", size: "lg" })}>
            {t.back_button}
          </Link>
      }
    />
  );
}
