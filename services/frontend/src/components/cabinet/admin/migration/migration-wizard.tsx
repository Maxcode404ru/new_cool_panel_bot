"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { UploadStep } from "@/components/cabinet/admin/migration/upload-step";
import { ConfigureStep } from "@/components/cabinet/admin/migration/configure-step";
import { ProgressStep } from "@/components/cabinet/admin/migration/progress-step";
import { ReportStep } from "@/components/cabinet/admin/migration/report-step";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminPlan, MigrationSessionOut } from "@/lib/api";

interface MigrationWizardProps {
  initialSession: MigrationSessionOut | null;
  initialSessionMissing: boolean;
  plans: AdminPlan[];
  t: Translations["admin_migration"];
  lang: Locale;
}

async function fetchSession(id: number): Promise<MigrationSessionOut | null> {
  const res = await fetch(`/api/cabinet/admin/migrations/bedolaga/${id}`);
  if (!res.ok) return null;
  return res.json();
}

export function MigrationWizard({ initialSession, initialSessionMissing, plans, t, lang }: MigrationWizardProps) {
  const router = useRouter();
  const [session, setSession] = useState<MigrationSessionOut | null>(initialSession);

  // "analyzing" is a transient status right after upload — poll once until
  // the synchronous analysis pass finishes and the session flips to "ready".
  useEffect(() => {
    if (session?.status !== "analyzing") return;
    const timer = setTimeout(async () => {
      const refreshed = await fetchSession(session.id);
      if (refreshed) setSession(refreshed);
    }, 1500);
    return () => clearTimeout(timer);
  }, [session?.status, session?.id]);

  function handleUploaded(newSession: MigrationSessionOut) {
    setSession(newSession);
    router.replace(`/admin/tools/db-migration?session=${newSession.id}`, { scroll: false });
  }

  function handleReset() {
    setSession(null);
    router.replace("/admin/tools/db-migration", { scroll: false });
  }

  if (!session) {
    return (
      <>
        {initialSessionMissing && <p className="text-sm text-accent-bright mb-4">{t.session_not_found}</p>}
        <UploadStep t={t} onUploaded={handleUploaded} />
      </>
    );
  }

  if (session.status === "analyzing") {
    return <p className="text-sm text-muted-foreground">{t.analyzing_notice}</p>;
  }

  if (session.status === "ready") {
    return <ConfigureStep session={session} plans={plans} t={t} onSessionUpdate={setSession} />;
  }

  if (
    session.status === "running" ||
    session.status === "stop_requested" ||
    session.status === "reconciling" ||
    session.status === "stopped"
  ) {
    return <ProgressStep session={session} t={t} onSessionUpdate={setSession} />;
  }

  // completed | completed_with_errors | failed
  return <ReportStep session={session} t={t} lang={lang} onReset={handleReset} onSessionUpdate={setSession} />;
}
