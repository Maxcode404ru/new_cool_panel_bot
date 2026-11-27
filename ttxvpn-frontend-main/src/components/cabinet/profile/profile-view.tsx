"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { formatDate } from "@/lib/format";
import { Switch } from "@/components/ui/switch";
import { IntegrationsCard } from "@/components/cabinet/profile/integrations-card";
import { MergeConfirmModal } from "@/components/cabinet/profile/merge-confirm-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetProfile, IntegrationStatus, ProviderStatus } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { profileExistsSupportRequiredProvider } from "@/lib/integration-errors";

interface ProfileBanner {
  kind: "success" | "error";
  text: string;
  action?: { href: string; label: string };
}

interface ProfileViewProps {
  profile: CabinetProfile;
  initialIntegrations: IntegrationStatus[] | null;
  providers: ProviderStatus[];
  linkedProvider: string | null;
  integrationError: string | null;
  pendingMergeProvider: string | null;
  t: Translations["profile"];
  lang: Locale;
}

export function ProfileView({
  profile,
  initialIntegrations,
  providers,
  linkedProvider,
  integrationError,
  pendingMergeProvider,
  t,
  lang,
}: ProfileViewProps) {
  const router = useRouter();
  const [autopay, setAutopay] = useState(profile.autopay_enabled);
  const [autopayPending, setAutopayPending] = useState(false);
  const [mergeOpen, setMergeOpen] = useState(Boolean(pendingMergeProvider));
  const [banner, setBanner] = useState<ProfileBanner | null>(
    linkedProvider
      ? { kind: "success", text: t.link_success.replace("{provider}", providerLabel(linkedProvider, t)) }
      : integrationError
        ? integrationErrorBanner(integrationError, t)
        : null
  );

  // Clear the ?linked=/?integration_error= query once shown, so a reload
  // doesn't re-trigger the banner.
  useEffect(() => {
    if (!linkedProvider && !integrationError) return;

    const url = new URL(window.location.href);
    url.searchParams.delete("linked");
    url.searchParams.delete("integration_error");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);

    if (linkedProvider) router.refresh();
  }, [integrationError, linkedProvider, router]);

  async function toggleAutopay(next: boolean) {
    setAutopay(next);
    setAutopayPending(true);
    try {
      const res = await fetch("/api/cabinet/settings/autopay", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ autopay_enabled: next }),
      });
      if (!res.ok) throw new Error("failed");
    } catch {
      setAutopay(!next);
      setBanner({ kind: "error", text: t.autopay_update_error });
    } finally {
      setAutopayPending(false);
    }
  }

  function handleMergeDone() {
    setMergeOpen(false);
    router.replace("/profile", { scroll: false });
    router.refresh();
  }

  const displayName = [profile.first_name, profile.last_name].filter(Boolean).join(" ") || profile.username || "—";

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>

      {banner && (
        <div
          className={`rounded-lg border px-4 py-3 text-sm ${
            banner.kind === "success"
              ? "border-green-500/30 bg-green-500/10 text-green-500"
              : "border-accent/30 bg-accent/10 text-accent-bright"
          }`}
        >
          <p>{banner.text}</p>
          {banner.action && (
            <Link
              href={banner.action.href}
              className={buttonVariants({ variant: "secondary", size: "sm", className: "mt-3" })}
            >
              {banner.action.label}
            </Link>
          )}
        </div>
      )}

      <Card>
        <h2 className="text-base font-semibold mb-4">{t.info_heading}</h2>
        <div className="space-y-3 text-sm">
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.name_label}</span>
            <span className="font-medium">{displayName}</span>
          </div>
          <div className="flex justify-between items-center">
            <span className="text-muted-foreground">{t.email_label}</span>
            <span className="font-medium text-right">
              {profile.email ?? "—"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.telegram_id_label}</span>
            <span className="font-medium">{profile.telegram_id ?? "—"}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.registered_label}</span>
            <span className="font-medium">{formatDate(profile.registered_at, lang)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.privilege_label}</span>
            <span className="font-medium">{profile.privilege_name}</span>
          </div>
        </div>
      </Card>

      <Card>
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <h2 className="text-base font-semibold">{t.autopay_heading}</h2>
            <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{t.autopay_description}</p>
          </div>
          <Switch
            checked={autopay}
            onCheckedChange={toggleAutopay}
            disabled={autopayPending}
            ariaLabel={t.autopay_heading}
          />
        </div>
      </Card>

      <IntegrationsCard
        initialIntegrations={initialIntegrations}
        providers={providers}
        t={t}
        onError={(text) => setBanner({ kind: "error", text })}
      />

      <ModalPresence>
        {mergeOpen && pendingMergeProvider && (
          <MergeConfirmModal
            provider={pendingMergeProvider}
            t={t}
            onDone={handleMergeDone}
            onCancel={handleMergeDone}
          />
        )}
      </ModalPresence>
    </div>
  );
}

function providerLabel(provider: string, t: Translations["profile"]): string {
  switch (provider) {
    case "telegram":
      return t.provider_telegram;
    case "google":
      return t.provider_google;
    case "yandex":
      return t.provider_yandex;
    case "discord":
      return t.provider_discord;
    case "github":
      return t.provider_github;
    default:
      return provider;
  }
}

function integrationErrorBanner(code: string, t: Translations["profile"]): ProfileBanner {
  const conflictProvider = profileExistsSupportRequiredProvider(code);
  if (conflictProvider) {
    return {
      kind: "error",
      text: t.link_profile_exists_support_required.replace("{provider}", providerLabel(conflictProvider, t)),
      action: { href: "/support", label: t.link_support_action },
    };
  }

  switch (code) {
    case "subscription_conflict_support_required":
    case "provider_identity_conflict_support_required":
    case "telegram_identity_conflict_support_required":
    case "referral_conflict_support_required":
    case "account_merge_support_required":
    case "potential_legacy_identity_support_required":
      return {
        kind: "error",
        text: t.link_support_required,
        action: { href: "/support", label: t.link_support_action },
      };
    case "provider_already_connected":
      return { kind: "error", text: t.link_already_connected_elsewhere };
    default:
      return { kind: "error", text: t.link_generic_error };
  }
}
