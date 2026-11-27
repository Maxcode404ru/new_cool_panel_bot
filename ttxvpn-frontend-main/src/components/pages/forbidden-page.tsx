"use client";

import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { AccessPerimeter } from "@/components/background/access-perimeter";
import { StatusPageShell } from "@/components/pages/status-page-shell";
import type { Translations } from "@/lib/i18n";

interface ForbiddenPageProps {
  t: Translations["forbidden"];
}

export function ForbiddenPage({ t }: ForbiddenPageProps) {
  return (
    <StatusPageShell
      background={<AccessPerimeter />}
      glowClassName="w-[560px] h-[340px] opacity-[0.05] blur-[140px]"
      label={{ left: t.label_left, right: t.label_right }}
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
